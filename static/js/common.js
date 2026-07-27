// Shared helpers used by editor.js / parse.js / index page inline script.

function showAlert(message, type) {
  type = type || "danger";
  var area = document.getElementById("alert-area");
  var div = document.createElement("div");
  div.className = "alert alert-" + type + " alert-dismissible fade show";
  div.role = "alert";
  div.textContent = message;
  var btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn-close";
  btn.setAttribute("data-bs-dismiss", "alert");
  div.appendChild(btn);
  area.appendChild(div);
}

function apiFetch(url, options) {
  options = options || {};
  return fetch(url, options).then(function (resp) {
    if (resp.ok) {
      return resp.json();
    }
    return resp.json().catch(function () {
      return { error: "请求失败 (HTTP " + resp.status + ")" };
    }).then(function (body) {
      throw new Error(body.error || "请求失败 (HTTP " + resp.status + ")");
    });
  });
}

function escapeHtml(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function downloadBlobResponse(resp, fallbackName) {
  var disposition = resp.headers.get("Content-Disposition") || "";
  var match = /filename=([^;]+)/.exec(disposition);
  var filename = match ? match[1].trim() : fallbackName;
  return resp.blob().then(function (blob) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  });
}
