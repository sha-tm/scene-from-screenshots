"""One-command baseline, coupled fitting, independent rebuild, and offline proof."""
import json
from pathlib import Path
import tempfile

from shared_geometry import apply_vector, parse_groups, search, settings, verify_rebuild
from trial import read_json, run_trial, save_state


def run_shared_trial(spec, session, browser, **services):
    if session.exists() and any(session.iterdir()):
        raise ValueError("Choose a new or empty session directory for --shared-fit")
    data = read_json(spec)
    groups = parse_groups(data)
    state = run_trial(spec, session, browser, **services)
    result = {"input": spec.name, "accepted_spec": spec.name if state["accepted"] else None,
              "groups": [], "decision": "unchanged" if state["accepted"] else "rejected",
              "reason": "No shared groups declared" if not groups else None}
    state["shared_fit"] = result
    save_state(session, state)
    if not state["accepted"]:
        result["reason"] = state["attempts"][0]["reason"]
        save_state(session, state)
        return state
    for group in groups:
        if not state["remaining"]:
            break
        old_kit = session / state["accepted"]["kit"]
        previous = read_json(old_kit / "proof.json")
        entry = {"id": group.name, "decision": "unchanged"}
        result["groups"].append(entry)
        if all(previous["views"][s+"/native"]["changed_pixels"] == 0 for s in group.scenes):
            entry["reason"] = "Already exact at native sizes"
            save_state(session, state)
            continue
        try:
            candidates, stats = search(old_kit, previous, group, browser)
        except ValueError as exc:
            entry["reason"] = str(exc)
            save_state(session, state)
            continue
        entry.update(stats)
        if not candidates:
            entry["reason"] = "No safe improvement in the bounded search"
            save_state(session, state)
            continue
        _, _, _, vector, hashes = candidates[0]
        updated = apply_vector(data, group, vector)
        fields, anchors = settings(group, vector)
        entry.update(shared=fields, anchors=anchors, eligible_candidates=len(candidates))
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="shared-", suffix=".json",
                                         dir=spec.parent, delete=False) as file:
            output = Path(file.name)
            json.dump(updated, file, ensure_ascii=False, indent=2)
            file.write("\n")
        kept = False
        try:
            state = run_trial(output, session, browser, **services, verify=lambda kit, proof:
                              verify_rebuild(previous, old_kit, proof, kit, hashes, group))
            review = state["attempts"][-1]
            entry["decision"] = review["decision"]
            kept = entry["decision"] == "accepted"
            if kept:
                data = updated
                result.update(accepted_spec=output.name, decision="improved", reason=None)
                entry["unrelated_changed_pixels"] = 0
            else:
                entry["reason"] = review["reason"]
        finally:
            if not kept:
                output.unlink(missing_ok=True)
        state["shared_fit"] = result
        save_state(session, state)
    if result["decision"] == "unchanged" and not result["reason"]:
        result["reason"] = "No safe shared candidate improved the accepted kit"
    result["baseline"] = {k: v["rgb_mae"] for k,v in state["attempts"][0]["reference_views"].items()}
    final = next(a for a in reversed(state["attempts"]) if a["kit"] == state["accepted"]["kit"])
    result["final"] = {k: v["rgb_mae"] for k,v in final["reference_views"].items()}
    state["shared_fit"] = result
    save_state(session, state)
    return state
