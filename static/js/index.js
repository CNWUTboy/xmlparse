function loadConfigList() {
  apiFetch("/api/configs").then(function (data) {
    var tbody = document.getElementById("config-list-body");
    tbody.innerHTML = "";
    if (!data.configs.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="text-muted">暂无保存的配置</td></tr>';
      return;
    }
    data.configs.forEach(function (cfg) {
      var tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(cfg.name) + "</td>" +
        "<td>" + escapeHtml(cfg.desc) + "</td>" +
        "<td>" + escapeHtml((cfg.updated_at || "").replace("T", " ").slice(0, 19)) + "</td>" +
        '<td>' +
        '<a class="btn btn-sm btn-outline-secondary" href="/editor?slug=' + encodeURIComponent(cfg.slug) + '">编辑</a> ' +
        '<a class="btn btn-sm btn-outline-secondary" href="/parse?slug=' + encodeURIComponent(cfg.slug) + '">解析字节流</a> ' +
        '<a class="btn btn-sm btn-outline-secondary" href="/api/configs/' + encodeURIComponent(cfg.slug) + '/export">导出</a> ' +
        '<button class="btn btn-sm btn-outline-danger" data-slug="' + escapeHtml(cfg.slug) + '">删除</button>' +
        "</td>";
      tbody.appendChild(tr);
    });
    tbody.querySelectorAll("button[data-slug]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var slug = btn.getAttribute("data-slug");
        if (!confirm("确认删除配置 " + slug + " ？此操作不可撤销。")) return;
        fetch("/api/configs/" + encodeURIComponent(slug), { method: "DELETE" })
          .then(function () { loadConfigList(); })
          .catch(function (e) { showAlert("删除失败: " + e.message); });
      });
    });
  }).catch(function (e) {
    showAlert("加载配置列表失败: " + e.message);
  });
}

document.getElementById("upload-input").addEventListener("change", function (evt) {
  var file = evt.target.files[0];
  if (!file) return;
  var formData = new FormData();
  formData.append("file", file);
  fetch("/api/parse-xml", { method: "POST", body: formData })
    .then(function (resp) {
      return resp.json().then(function (body) {
        if (!resp.ok) throw new Error(body.error || "解析失败");
        return body;
      });
    })
    .then(function (body) {
      sessionStorage.setItem("xmlparse:pending_protocol", JSON.stringify(body.protocol));
      window.location.href = "/editor";
    })
    .catch(function (e) {
      showAlert("上传解析失败: " + e.message);
    });
});

loadConfigList();
