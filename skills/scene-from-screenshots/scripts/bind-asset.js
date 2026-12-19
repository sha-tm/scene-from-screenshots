"use strict";
globalThis.bindAsset = function (node, url) {
  if (node.tagName === "IMG") node.setAttribute("src", url);
  else node.style.borderImageSource = 'url("' + url + '")';
};
