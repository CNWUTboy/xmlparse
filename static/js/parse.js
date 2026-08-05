var RESULT_COLUMNS = ["名称", "位偏移", "长度", "类型", "原始HEX", "解析值", "说明"];

function formatLength(node) {
  if (node.unit === "bit") return node.bit_length + " 位";
  return node.length + " 字节";
}

function fieldResultRow(node, level) {
  var tr = document.createElement("tr");
  var cells = [
    node.name,
    node.bit_offset,
    formatLength(node),
    node.type,
    node.raw_hex,
    node.value,
    node.desc,
  ];
  cells.forEach(function (val, i) {
    var td = document.createElement("td");
    if (i === 0) td.style.paddingLeft = (level * 20 + 8) + "px";
    td.textContent = val == null ? "" : val;
    tr.appendChild(td);
  });
  return tr;
}

function groupHeaderRow(node, level) {
  var tr = document.createElement("tr");
  tr.className = "tree-row-group";
  var nameTd = document.createElement("td");
  nameTd.style.paddingLeft = (level * 20) + "px";
  nameTd.textContent = node.name + " [分组 x" + node.repeat_count + "]";
  tr.appendChild(nameTd);
  for (var i = 0; i < 4; i++) tr.appendChild(document.createElement("td"));
  var descTd = document.createElement("td");
  tr.appendChild(document.createElement("td"));
  descTd.textContent = node.desc || "";
  tr.appendChild(descTd);
  return tr;
}

function instanceLabelRow(groupName, index, level) {
  var tr = document.createElement("tr");
  var td0 = document.createElement("td");
  td0.style.paddingLeft = (level * 20) + "px";
  td0.className = "small-muted";
  td0.textContent = groupName + "[" + index + "]";
  tr.appendChild(td0);
  for (var i = 0; i < 6; i++) tr.appendChild(document.createElement("td"));
  return tr;
}

function buildResultRows(nodes, level, rows) {
  nodes.forEach(function (node) {
    if (node.kind === "field") {
      if (node.visible !== false) rows.push(fieldResultRow(node, level));
    } else {
      rows.push(groupHeaderRow(node, level));
      node.instances.forEach(function (instanceFields, i) {
        rows.push(instanceLabelRow(node.name, i, level + 1));
        buildResultRows(instanceFields, level + 2, rows);
      });
    }
  });
}

function renderResultTable(container, title, nodes) {
  var wrap = document.createElement("div");
  wrap.className = "mb-4";
  var h = document.createElement("div");
  h.className = "section-title mb-2";
  h.textContent = title;
  wrap.appendChild(h);

  var table = document.createElement("table");
  table.className = "table table-bordered table-sm tree-table";
  var thead = document.createElement("thead");
  var headRow = document.createElement("tr");
  RESULT_COLUMNS.forEach(function (label) {
    var th = document.createElement("th");
    th.textContent = label;
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  var tbody = document.createElement("tbody");
  var rows = [];
  buildResultRows(nodes, 0, rows);
  if (!rows.length) {
    var tr = document.createElement("tr");
    var td = document.createElement("td");
    td.colSpan = RESULT_COLUMNS.length;
    td.className = "text-muted";
    td.textContent = "(空)";
    tr.appendChild(td);
    rows.push(tr);
  }
  rows.forEach(function (r) { tbody.appendChild(r); });
  table.appendChild(tbody);
  wrap.appendChild(table);
  container.appendChild(wrap);
}

function loadConfigOptions(preselectSlug) {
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
      if (cfg.slug === preselectSlug) opt.selected = true;
      sel.appendChild(opt);
    });
  });
}

document.getElementById("parse-btn").addEventListener("click", function () {
  var slug = document.getElementById("config-select").value;
  if (!slug) { showAlert("请先选择一个协议配置"); return; }
  var hex = document.getElementById("hex-input").value;
  var file = document.getElementById("file-input").files[0];

  var formData = new FormData();
  formData.append("slug", slug);
  if (file) formData.append("file", file);
  else formData.append("hex", hex);

  fetch("/api/parse-stream", { method: "POST", body: formData })
    .then(function (resp) {
      return resp.json().then(function (body) {
        if (!resp.ok) throw new Error(body.error || "解析失败");
        return body;
      });
    })
    .then(function (result) {
      var container = document.getElementById("result-area");
      container.innerHTML = "";
      var summary = document.createElement("div");
      summary.className = "small-muted mb-2";
      summary.textContent = "已消耗 " + result.consumed + " / " + result.total + " 字节";
      container.appendChild(summary);
      renderResultTable(container, "报文头 (Header) 解析结果", result.header);
      renderResultTable(container, "报文体 (Body) 解析结果", result.body);
    })
    .catch(function (e) { showAlert("解析失败: " + e.message); });
});

var params = new URLSearchParams(window.location.search);
loadConfigOptions(params.get("slug"));
