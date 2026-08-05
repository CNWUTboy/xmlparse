var currentProtocol = null;

function loadConfigOptions() {
  return apiFetch("/api/configs").then(function (data) {
    var sel = document.getElementById("config-select");
    sel.innerHTML = "";
    if (!data.configs.length) {
      sel.innerHTML = '<option value="">(暂无已保存配置，请先在编辑器中保存)</option>';
      return;
    }
    data.configs.forEach(function (cfg) {
      var opt = document.createElement("option");
      opt.value = cfg.slug;
      opt.textContent = cfg.name + " (" + cfg.slug + ")";
      sel.appendChild(opt);
    });
  });
}

function hasGroup(nodes) {
  return nodes.some(function (n) { return n.kind === "group"; });
}

function formatLength(node) {
  if (node.unit === "bit") return node.length + " 位";
  return node.length + " 字节";
}

function buildFieldInputRow(node) {
  var tr = document.createElement("tr");
  [node.name, node.type, formatLength(node), node.desc || ""].forEach(function (text) {
    var td = document.createElement("td");
    td.textContent = text;
    tr.appendChild(td);
  });
  var valueTd = document.createElement("td");
  var input = document.createElement("input");
  input.className = "form-control form-control-sm";
  input.dataset.fieldName = node.name;
  valueTd.appendChild(input);
  tr.appendChild(valueTd);
  return tr;
}

function renderFieldsTable(title, nodes) {
  var wrap = document.createElement("div");
  wrap.className = "mb-4";
  var h = document.createElement("div");
  h.className = "section-title mb-2";
  h.textContent = title;
  wrap.appendChild(h);

  var table = document.createElement("table");
  table.className = "table table-bordered table-sm tree-table";
  var thead = document.createElement("thead");
  thead.innerHTML = "<tr><th>名称</th><th>类型</th><th>长度</th><th>说明</th><th>取值</th></tr>";
  table.appendChild(thead);
  var tbody = document.createElement("tbody");
  nodes.forEach(function (node) {
    if (node.kind === "field") tbody.appendChild(buildFieldInputRow(node));
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  return wrap;
}

function renderFields() {
  var area = document.getElementById("fields-area");
  area.innerHTML = "";
  var warning = document.getElementById("group-warning");
  var btn = document.getElementById("serialize-btn");
  if (!currentProtocol) {
    warning.classList.add("d-none");
    btn.disabled = false;
    return;
  }

  var containsGroup = hasGroup(currentProtocol.header) || hasGroup(currentProtocol.body);
  warning.classList.toggle("d-none", !containsGroup);
  btn.disabled = containsGroup;

  area.appendChild(renderFieldsTable("报文头 (Header)", currentProtocol.header));
  area.appendChild(renderFieldsTable("报文体 (Body)", currentProtocol.body));
}

function loadSelectedConfig() {
  var slug = document.getElementById("config-select").value;
  document.getElementById("result-area").innerHTML = "";
  if (!slug) {
    currentProtocol = null;
    renderFields();
    return;
  }
  apiFetch("/api/configs/" + encodeURIComponent(slug)).then(function (data) {
    currentProtocol = data.protocol;
    renderFields();
  }).catch(function (e) { showAlert("加载配置失败: " + e.message); });
}

function collectValues() {
  var values = {};
  document.querySelectorAll("#fields-area input[data-field-name]").forEach(function (input) {
    values[input.dataset.fieldName] = input.value;
  });
  return values;
}

function formatHexSpaced(hex) {
  var parts = hex.match(/.{1,2}/g);
  return parts ? parts.join(" ") : "";
}

document.getElementById("config-select").addEventListener("change", loadSelectedConfig);

document.getElementById("serialize-btn").addEventListener("click", function () {
  var slug = document.getElementById("config-select").value;
  if (!slug) { showAlert("请先选择一个协议配置"); return; }
  var values = collectValues();
  fetch("/api/serialize-stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ slug: slug, values: values }),
  })
    .then(function (resp) {
      return resp.json().then(function (body) {
        if (!resp.ok) throw new Error(body.error || "序列化失败");
        return body;
      });
    })
    .then(function (result) {
      var container = document.getElementById("result-area");
      container.innerHTML = "";
      var summary = document.createElement("div");
      summary.className = "mb-2";
      summary.textContent = "结果（" + result.length + " 字节）：" + formatHexSpaced(result.hex);
      container.appendChild(summary);
      var downloadBtn = document.createElement("button");
      downloadBtn.className = "btn btn-outline-primary btn-sm";
      downloadBtn.textContent = "下载为二进制文件";
      downloadBtn.addEventListener("click", function () {
        var bytes = result.hex.match(/.{1,2}/g).map(function (h) { return parseInt(h, 16); });
        var blob = new Blob([new Uint8Array(bytes)], { type: "application/octet-stream" });
        var url = URL.createObjectURL(blob);
        var a = document.createElement("a");
        a.href = url;
        a.download = (slug || "stream") + ".bin";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      });
      container.appendChild(downloadBtn);
    })
    .catch(function (e) { showAlert("序列化失败: " + e.message); });
});

loadConfigOptions().then(function () {
  var params = new URLSearchParams(window.location.search);
  var pre = params.get("slug");
  if (pre) document.getElementById("config-select").value = pre;
  loadSelectedConfig();
});
