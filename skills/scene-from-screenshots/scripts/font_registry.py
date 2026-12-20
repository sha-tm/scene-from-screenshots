"""Portable font registry: optional lookup and explicit preparation, never fetch for fitting."""
from functools import lru_cache
import hashlib
from io import BytesIO
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import unicodedata

from graphic_fit import require

REGISTRY=Path(__file__).resolve().parent.parent/"references"/"font-registry.json"
ID=re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
SHA=re.compile(r"^[a-f0-9]{64}$")
FONT_TYPES=(".otf",".ttf",".ttc",".woff",".woff2")
MAX_FONTS=6
MAX_FILE=32*1024*1024


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def read_limited(file):
    with file.open("rb") as f:
        blob=f.read(MAX_FILE+1)
    require(len(blob)<=MAX_FILE,"Font or license exceeds lookup size limit")
    return blob


@lru_cache(maxsize=1)
def registry():
    result=json.loads(REGISTRY.read_text(encoding="utf-8"))
    require(result["schema"]==1,"Unknown font registry schema")
    return result


def normalized(name):
    return " ".join(name.casefold().split())


def requested_chars(text):
    return {ord(c) for c in text if unicodedata.category(c) not in {"Cc","Cf"}}


def metadata(blob,index=0):
    from fontTools.ttLib import TTFont
    with TTFont(BytesIO(blob),fontNumber=index,lazy=True) as f:
        n=f["name"]
        return {"family":n.getDebugName(16) or n.getDebugName(1),
                "legacy_family":n.getDebugName(1),"postscript":n.getDebugName(6),
                "version":n.getDebugName(5),"glyphs":frozenset(f.getBestCmap() or {}),
                "weight":f["OS/2"].usWeightClass,"width":f["OS/2"].usWidthClass,
                "italic":bool(f["OS/2"].fsSelection & 1),
                "axis_defaults":{a.axisTag:a.defaultValue for a in f["fvar"].axes} if "fvar" in f else {},
                "axes":{a.axisTag:[a.minValue,a.maxValue] for a in f["fvar"].axes} if "fvar" in f else {}}


def identity(meta,family,weight,width,text,postscript=None,axes=None):
    families={normalized(meta[k]) for k in ("family","legacy_family") if meta[k]}
    axes=axes or {}
    defined=meta["axes"]
    correct_axes=(set(axes)==set(defined) and all(defined[k][0]<=v<=defined[k][1] for k,v in axes.items()))
    return (normalized(family) in families and axes.get("wght",meta["weight"])==weight
            and meta["width"]==width and not meta["italic"] and correct_axes and
            (not postscript or meta["postscript"]==postscript) and requested_chars(text)<=meta["glyphs"])


def font_paths(family):
    # fc-list enumerates installed names; fc-match would silently accept substitutes.
    if platform.system()=="Linux" and shutil.which("fc-list"):
        p=subprocess.run(["fc-list",family or ":","-f","%{file}\t%{index}\n"],
                         capture_output=True,text=True,timeout=10)
        values=[]
        for row in p.stdout.splitlines():
            file,sep,index=row.rpartition("\t")
            if sep and index.isdigit() and int(index)<256:
                values.append((Path(file),int(index)))
        return sorted(set(values),key=lambda p:(str(p[0]),p[1]))[:100 if family else 1500]
    if platform.system()=="Darwin":
        from fontTools.ttLib import TTCollection
        roots=[Path("/System/Library/Fonts"),Path("/Library/Fonts"),Path.home()/"Library/Fonts"]
        def indices(p):
            if p.suffix.lower()!=".ttc":return range(1)
            try:
                with TTCollection(p,lazy=True) as f:return range(min(32,len(f.fonts)))
            except (ValueError,OSError):return range(0)
        files=sorted({p for r in roots if r.exists() for p in r.rglob("*")
                      if p.is_file() and p.suffix.lower() in FONT_TYPES})[:1500]
        return [(p,i) for p in files for i in indices(p)]
    return []


def local_faces(family,weight,width,text):
    from fontTools.ttLib import TTLibError
    auto=normalized(family)=="auto"
    names=({row["family"] for key in ("popular","body_popular") for row in registry()[key]}
           if auto else {family})
    names-={"system-ui","sans-serif","Apple system"}
    lookup={normalized(n):n for n in names}
    found=[]
    previous,blob=None,None
    for path,index in font_paths("" if auto else family):
        try:
            if path!=previous:
                previous,blob=None,read_limited(path)
                previous=path
            m=metadata(blob,index)
        except (ValueError,OSError,TTLibError,KeyError):
            continue
        options={lookup[normalized(m[k])] for k in ("family","legacy_family")
                 if m[k] and normalized(m[k]) in lookup}
        axes={k:(weight if k=="wght" else v) for k,v in m["axis_defaults"].items()}
        for requested in sorted(options):
            if identity(m,requested,weight,width,text,axes=axes):
                found.append({"file":str(path),"index":index,"sha256":digest(blob),
                              "requested":requested,"family":m["family"],"postscript":m["postscript"],
                              "version":m["version"]})
    return found


def ordered(family,weight,width):
    data=registry()
    popular={normalized(x["family"]):x for x in data["popular"]}
    faces={x["id"]:x for x in data["faces"]}
    if normalized(family)=="auto":
        rank={key:row["rank"] for key,row in popular.items()}
        for f in sorted(faces.values(),key=lambda x:(rank.get(normalized(x["family"]),999),x["id"])):
            if f["weight"]==weight and f.get("width",5)==width:
                yield f,"popularity-prior"
        return
    exact=[x for x in faces.values() if normalized(x["family"])==normalized(family)
           and x["weight"]==weight and x.get("width",5)==width]
    row=popular.get(normalized(family),{})
    scores=row.get("neighbors") or {}
    ranks=(r for f in exact for r in scores.get(f["id"],[]))
    neighbors=[faces[n["id"]] for n in ranks if n["id"] in faces
               and faces[n["id"]]["weight"]==weight]
    seen=set()
    for x,label in [(x,"exact-family") for x in exact]+[(x,"measured-neighbor") for x in neighbors]:
        if x["id"] not in seen:
            seen.add(x["id"])
            yield x,label


def cached(face,cache,text):
    portable=face.get("stage") or {}
    id=face["id"]
    variant=portable.get("format","")
    fs=portable.get("sha256","")
    ls=face.get("license_sha256","")
    if not (face.get("redistributable") is True and ID.fullmatch(id) and
            variant in {"woff","woff2"} and SHA.fullmatch(fs) and SHA.fullmatch(ls)
            and not portable.get("changed_tables")
            and (portable.get("chromium_verification") or {}).get("status")=="pixel-identical"):
        return None
    f=cache/(id+"."+variant)
    l=cache/(id+"-license.txt")
    if not f.is_file() or not l.is_file():return None
    b=read_limited(f)
    require(digest(b)==fs and digest(read_limited(l))==ls,f"Font cache checksum mismatch: {id}")
    m=metadata(b)
    if not identity(m,face["family"],face["weight"],face.get("width",5),text,face["postscript"],face.get("axes")):
        return None
    form={"font":f,"license":l,"postscript":m["postscript"],"sha256":fs,"version":m["version"],
          "axes":face.get("axes") or {}}
    return form


def verify_system(rows,text,weight,browser):
    from playwright.sync_api import Error,sync_playwright
    if not rows:return
    versions={}
    for row in rows:
        versions.setdefault(row["postscript"],set()).add(row["sha256"])
    try:
        with sync_playwright() as pw,pw.chromium.launch(executable_path=browser) as chromium:
            page=chromium.new_page(offline=True)
            page.set_content('<span id="specimen"></span>')
            cdp=page.context.new_cdp_session(page)
            cdp.send("DOM.enable")
            cdp.send("CSS.enable")
            node=cdp.send("DOM.querySelector",{"nodeId":cdp.send("DOM.getDocument")["root"]["nodeId"],
                                              "selector":"#specimen"})["nodeId"]
            for i,row in enumerate(rows):
                ps=row["postscript"]
                if not ps or len(versions[ps])!=1:
                    row["chromium"]="ambiguous-physical-identity"
                    continue
                loaded=page.evaluate("""async ([ps,text,weight,name])=>{
                    for(const f of [...document.fonts])document.fonts.delete(f);
                    const f=new FontFace(name,'local('+JSON.stringify(ps)+')',
                                         {weight:String(weight)});
                    try {await f.load()}catch(e){return false}
                    document.fonts.add(f);
                    const n=document.querySelector('#specimen');
                    n.textContent=text;
                    n.style.cssText='font-family:'+name+';font-synthesis:none;font-weight:'+weight;
                    await document.fonts.ready;
                    n.getBoundingClientRect();
                    return true;
                }""",[ps,text or "Aa",weight,f"VerifiedLocal{i}"])
                actual=cdp.send("CSS.getPlatformFontsForNode",{"nodeId":node})["fonts"] if loaded else []
                actual=[f for f in actual if f["glyphCount"]]
                row["chromium"]="verified-system-face" if actual and all(
                    f.get("postScriptName")==ps for f in actual) else "not-verified"
    except Error:
        for row in rows:
            row.setdefault("chromium","unavailable")


def inspect(family,weight,width,text,cache,browser=None):
    local=local_faces(family,weight,width,text)
    verify_system(local,text,weight,browser)
    rows=[]
    for f,kind in ordered(family,weight,width):
        own=cached(f,cache,text)
        rows.append({"id":f["id"],"status":kind,"portable_ready":own is not None,
                     "source":f["upstream"],"license":f["license"]})
    ranked=[]
    baselines=[]
    if normalized(family)=="auto":
        checked={normalized(r["requested"]) for r in local if r["chromium"]=="verified-system-face"}
        known={normalized(r["requested"]) for r in local}
        def system_status(entry):
            key=normalized(entry["family"])
            if key in checked:return "verified-system-face"
            if key in known:return "not-verified"
            return "not-installed-or-no-glyph-coverage"
        def shortlist(key):
            return [{k:r[k] for k in ("rank","family","sites")}|{"system":system_status(r)} for r in registry()[key]]
        ranked=shortlist("popular")
        baselines=shortlist("body_popular")
    return {"requested":family,"weight":weight,"width":width,"system_lookup_order":ranked,
            "system_exact":local,"portable":rows,"body_baseline_probes":baselines,
            "note":"System identities are diagnostic unless independently licensed and pinned for export."}


def prepare(family,weight,width,text,cache):
    """Only explicit CLI option prepares group bytes; normal lookup/fitting is offline."""
    from urllib.parse import urlparse
    from fontTools.ttLib import TTFont

    def get(url,pin):
        allowed={"raw.githubusercontent.com"}
        require(isinstance(pin,str) and SHA.fullmatch(pin),"Missing trusted font source pin")
        q=urlparse(url)
        require(q.scheme=="https" and q.netloc in allowed,"Unexpected font source host")
        require(shutil.which("curl"),"Explicit font preparation requires curl")
        transfer=subprocess.run(["curl","-fSs","--proto","=https","--connect-timeout","8",
                                 "--max-time","45","--retry","1","--max-filesize",str(MAX_FILE),"--",url],
                                capture_output=True,timeout=110)
        require(transfer.returncode==0,"Pinned upstream font unavailable; use a prefilled cache")
        value=transfer.stdout
        require(len(value)<=MAX_FILE and digest(value)==pin,"Trusted font download checksum mismatch")
        return value

    result=[]
    system=local_faces(family,weight,width,text) if normalized(family)!="auto" else []
    entries=list(ordered(family,weight,width))
    require(normalized(family)!="auto","Choose a family to prepare a bounded font group")
    for f,kind in entries[:3]:
        stage=f.get("stage") or {}
        if (not f.get("redistributable") or not stage or stage.get("changed_tables")
                or (stage.get("chromium_verification") or {}).get("status")!="pixel-identical"):
            continue
        if cached(f,cache,text):
            result.append({"id":f["id"],"downloaded":False,"status":"already cached"})
            if kind=="exact-family":break
            continue
        portable=f["stage"]
        id=f["id"]
        require(ID.fullmatch(id) and portable["format"] in {"woff","woff2"},"Invalid portable font record")
        approved,path=None,None
        if system and kind!="exact-family":break
        for candidate,index in font_paths(f["family"]):
            if index!=0:continue
            local=read_limited(candidate)
            if digest(local)==f["sha256"]:
                approved,path=local,candidate
                break
        if system and approved is None:
            continue
        if approved is not None:
            files=(cache/(id+"-license.txt"),path.parent/"OFL.txt",path.parent/"LICENSE.txt",
                   Path("/usr/share/doc/fonts-liberation/copyright"))
            notice=next((x for x in files if x.is_file()
                         and digest(read_limited(x))==f["license_sha256"]),None)
        else:
            notice=None
        if notice is not None:
            license=read_limited(notice)
        elif system or f["source"]=="linux-local-liberation":
            continue  # Nothing is fetched when the exact system face already exists.
        else:
            url=f["license_url"].replace("https://github.com/","https://raw.githubusercontent.com/").replace("/blob/","/")
            license=get(url,f["license_sha256"])
        data=approved if approved is not None else get(f["url"],f["sha256"])
        dst=BytesIO()
        if portable["format"]=="woff2":
            from fontTools.ttLib.woff2 import compress
            compress(BytesIO(data),dst,transform_tables=[])
        else:
            with TTFont(BytesIO(data),recalcTimestamp=False,recalcBBoxes=False) as ft:
                ft.flavor="woff"
                ft.save(dst,reorderTables=False)
        value=dst.getvalue()
        require(digest(value)==portable["sha256"],f"Prepared font checksum mismatch: {id}")
        m=metadata(value)
        if not identity(m,f["family"],weight,f.get("width",5),text,f["postscript"],f.get("axes")):continue
        cache.mkdir(parents=True,exist_ok=True)
        for path,blob in ((cache/(id+"."+portable["format"]),value),(cache/(id+"-license.txt"),license)):
            if path.exists():
                require(path.is_file() and not path.is_symlink() and digest(read_limited(path))==digest(blob),
                        f"Different file already in font cache: {path.name}")
            else:
                with path.open("xb") as dest:dest.write(blob)
        result.append({"id":id,"downloaded":approved is None,"status":kind})
        if kind=="exact-family":break
    return result


def stage(spec,cache):
    from trial import read_json
    from graphic_fit import target
    data=read_json(spec)
    fonts=data.setdefault("fonts",{})
    declared=tuple(fonts)
    destination=spec.parent/"resolved-fonts"
    changed=False
    report=[]
    for group in data.get("type_groups",[]):
        lookup=group.get("font_lookup")
        if lookup is None:continue
        family=lookup["family"]
        weight=lookup.get("weight",400)
        width=lookup.get("width",5)
        require(isinstance(family,str) and 0<len(family)<=100 and type(weight) is int
                and 100<=weight<=900 and type(width) is int and 1<=width<=9,"Invalid font lookup")
        labels=[]
        for i in group["instances"]:
            _,node,owner,definition=target(data,i["scene"],i["layer"])
            text=node.get("text")
            if owner and isinstance(text,str) and text.startswith("$"):
                slot=text[1:]
                text=owner.get("slots",{}).get(slot,definition.get("slots",{}).get(slot))
            require(isinstance(text,str),"Font lookup requires authored live text")
            labels.append(text)
        text=" ".join(labels)
        ids=list(group.get("fonts",declared))
        available=[]
        for f,kind in ordered(family,weight,width):
            if len(ids)>=MAX_FONTS or len(available)>=3:break
            form=cached(f,cache,text)
            if form is None:continue
            id=f["id"]
            require(id not in fonts or fonts[id].get("sha256")==form["sha256"],
                    f"Font registry ID collides with authored entry: {id}")
            destination.mkdir(exist_ok=True)
            require(destination.is_dir() and not destination.is_symlink(),"Unsafe font staging directory")
            for key in ("font","license"):
                src=form[key];dest=destination/src.name
                if dest.exists():
                    require(dest.is_file() and not dest.is_symlink() and digest(read_limited(dest))==digest(read_limited(src)),
                            f"Unsafe or different staged font: {src.name}")
                else:
                    with dest.open("xb") as out:out.write(read_limited(src))
            fonts[id]={"file":str((destination/form["font"].name).relative_to(spec.parent)),
                       "license":str((destination/form["license"].name).relative_to(spec.parent)),
                       "weight":f["weight"],"postscript":form["postscript"],"sha256":form["sha256"],
                       "axes":form["axes"]}
            if id not in ids:ids.append(id)
            available.append({"id":id,"status":kind,"version":form["version"]})
            changed=True
        group["fonts"]=ids
        report.append({"group":group["id"],"requested":family,"portable":available})
    if not changed:return spec,report
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=spec.parent,
                                     prefix="resolved-fonts-",suffix=".json",delete=False) as out:
        json.dump(data,out,ensure_ascii=False,indent=2)
        return Path(out.name),report
