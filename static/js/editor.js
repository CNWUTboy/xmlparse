var TYPE_OPTIONS = ["uint4", "uint8", "uint16", "uint32", "int8", "int16", "int32", "int", "string", "hex", "bcd"];

var state = {
  name: "", version: "", desc: "",
  header: [], body: [], types: [], extraColumns: [],
  slug: INITIAL_SLUG || null,
};

var headerContainer = document.getElementById("header-section");
var bodyContainer = document.getElementById("body-section");
var typesContainer = document.getElementById("types-section");

function fieldTypeOptions() {
  var custom = state.types.map(function (t) { return t.name; }).filter(function (n) { return n; });
  return TYPE_OPTIONS.concat(custom.filter(function (n) { return TYPE_OPTIONS.indexOf(n) === -1; }));
}

function rerender() {
  renderTypesTable();
  var typeOptions = fieldTypeOptions();
  TreeTable.renderSection(headerContainer, state.header, state.extraColumns, typeOptions, rerender, removeExtraColumn);
  TreeTable.renderSection(bodyContainer, state.body, state.extraColumns, typeOptions, rerender, removeExtraColumn);
}

function removeExtraColumn(key) {
  TreeTable.removeColumn(state.header, key);
  TreeTable.removeColumn(state.body, key);
  var idx = state.extraColumns.indexOf(key);
  if (idx !== -1) state.extraColumns.splice(idx, 1);
  rerender();
}

function typeDefInput(value, oninput, extraAttrs) {
  var el = document.createElement("input");
  el.className = "form-control form-control-sm";
  el.value = value == null ? "" : value;
  if (extraAttrs) Object.keys(extraAttrs).forEach(function (k) { el.setAttribute(k, extraAttrs[k]); });
  el.addEventListener("input", function () { oninput(el.value); });
  return el;
}

function renderTypesTable() {
  typesContainer.innerHTML = "";
  if (!state.types.length) {
    var empty = document.createElement("div");
    empty.className = "small-muted";
    empty.textContent = "(未定义自定义类型)";
    typesContainer.appendChild(empty);
    return;
  }
  var table = document.createElement("table");
  table.className = "table table-bordered table-sm tree-table";
  var thead = document.createElement("thead");
  thead.innerHTML =
    "<tr><th>类型名</th><th>基础类型</th><th>位数(bits)</th><th>默认字节序</th><th>说明</th><th>操作</th></tr>";
  table.appendChild(thead);
  var tbody = document.createElement("tbody");

  state.types.forEach(function (t, idx) {
    var tr = document.createElement("tr");

    var nameTd = document.createElement("td");
    nameTd.appendChild(typeDefInput(t.name, function (v) { t.name = v; rerender(); }));
    tr.appendChild(nameTd);

    var baseTd = document.createElement("td");
    var baseSel = document.createElement("select");
    baseSel.className = "form-select form-select-sm";
    TYPE_OPTIONS.forEach(function (opt) {
      var o = document.createElement("option");
      o.value = opt; o.textContent = opt;
      if (opt === t.base) o.selected = true;
      baseSel.appendChild(o);
    });
    baseSel.addEventListener("change", function () { t.base = baseSel.value; });
    baseTd.appendChild(baseSel);
    tr.appendChild(baseTd);

    var bitsTd = document.createElement("td");
    bitsTd.appendChild(typeDefInput(t.bits, function (v) {
      t.bits = v === "" ? null : (parseInt(v, 10) || 0);
    }, { type: "number", min: "1", placeholder: "如 4" }));
    tr.appendChild(bitsTd);

    var endianTd = document.createElement("td");
    var endianSel = document.createElement("select");
    endianSel.className = "form-select form-select-sm";
    [["", "-"], ["big", "big"], ["little", "little"]].forEach(function (pair) {
      var o = document.createElement("option");
      o.value = pair[0]; o.textContent = pair[1];
      if (pair[0] === (t.endian || "")) o.selected = true;
      endianSel.appendChild(o);
    });
    endianSel.addEventListener("change", function () { t.endian = endianSel.value; });
    endianTd.appendChild(endianSel);
    tr.appendChild(endianTd);

    var descTd = document.createElement("td");
    descTd.appendChild(typeDefInput(t.desc, function (v) { t.desc = v; }));
    tr.appendChild(descTd);

    var actionTd = document.createElement("td");
    var delBtn = document.createElement("button");
    delBtn.className = "btn btn-sm btn-outline-danger";
    delBtn.textContent = "删除";
    delBtn.addEventListener("click", function () {
      state.types.splice(idx, 1);
      rerender();
    });
    actionTd.appendChild(delBtn);
    tr.appendChild(actionTd);

    tbody.appendChild(tr);
  });

  table.appendChild(tbody);
  typesContainer.appendChild(table);
}

document.getElementById("add-type-btn").addEventListener("click", function () {
  state.types.push({ name: "new_type", base: "int", bits: null, endian: "", desc: "" });
  rerender();
});

document.getElementById("proto-name").addEventListener("input", function (e) { state.name = e.target.value; });
document.getElementById("proto-version").addEventListener("input", function (e) { state.version = e.target.value; });
document.getElementById("proto-desc").addEventListener("input", function (e) { state.desc = e.target.value; });

document.getElementById("add-column-btn").addEventListener("click", function () {
  var key = prompt("输入新列的属性名（建议使用英文/数字/下划线）：");
  if (!key) return;
  key = key.trim();
  if (!key || state.extraColumns.indexOf(key) !== -1) return;
  state.extraColumns.push(key);
  TreeTable.addColumn(state.header, key);
  TreeTable.addColumn(state.body, key);
  rerender();
});

function loadTypes() {
  return apiFetch("/api/types").then(function (data) {
    TYPE_OPTIONS.length = 0;
    data.types.forEach(function (t) { TYPE_OPTIONS.push(t); });
  }).catch(function () { /* keep fallback defaults */ });
}

function collectExtraColumns(nodes, set) {
  nodes.forEach(function (n) {
    Object.keys(n.extra || {}).forEach(function (k) { set.add(k); });
    if (n.kind === "group") collectExtraColumns(n.children, set);
  });
}

function fillMissingExtraKeys(nodes, keys) {
  nodes.forEach(function (n) {
    keys.forEach(function (k) { if (!(k in n.extra)) n.extra[k] = ""; });
    if (n.kind === "group") fillMissingExtraKeys(n.children, keys);
  });
}

function applyProtocolDict(dict) {
  state.name = dict.name || "";
  state.version = dict.version || "";
  state.desc = dict.desc || "";
  state.types = dict.types || [];
  state.header = dict.header || [];
  state.body = dict.body || [];

  var keySet = new Set();
  collectExtraColumns(state.header, keySet);
  collectExtraColumns(state.body, keySet);
  state.extraColumns = Array.from(keySet);
  fillMissingExtraKeys(state.header, state.extraColumns);
  fillMissingExtraKeys(state.body, state.extraColumns);

  document.getElementById("proto-name").value = state.name;
  document.getElementById("proto-version").value = state.version;
  document.getElementById("proto-desc").value = state.desc;
}

function cleanTypeDef(t) {
  return {
    name: t.name, base: t.base,
    bits: t.bits === "" || t.bits == null ? null : parseInt(t.bits, 10) || 0,
    endian: t.endian || "", desc: t.desc || "",
  };
}

function buildProtocolDict() {
  return {
    name: state.name, version: state.version, desc: state.desc,
    types: state.types.map(cleanTypeDef),
    header: state.header.map(TreeTable.cleanNode),
    body: state.body.map(TreeTable.cleanNode),
  };
}

document.getElementById("save-btn").addEventListener("click", function () {
  var payload = { protocol: buildProtocolDict(), slug: state.slug, desc: state.desc };
  fetch("/api/configs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
    .then(function (resp) {
      return resp.json().then(function (body) {
        if (!resp.ok) throw new Error(body.error || "保存失败");
        return body;
      });
    })
    .then(function (body) {
      state.slug = body.slug;
      history.replaceState(null, "", "/editor?slug=" + encodeURIComponent(state.slug));
      document.getElementById("goto-parse-btn").href = "/parse?slug=" + encodeURIComponent(state.slug);
      showAlert("保存成功", "success");
    })
    .catch(function (e) { showAlert("保存失败: " + e.message); });
});

document.getElementById("export-btn").addEventListener("click", function () {
  fetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ protocol: buildProtocolDict() }),
  })
    .then(function (resp) {
      if (!resp.ok) return resp.json().then(function (b) { throw new Error(b.error || "导出失败"); });
      return downloadBlobResponse(resp, (state.name || "protocol") + ".xml");
    })
    .catch(function (e) { showAlert("导出失败: " + e.message); });
});

document.getElementById("excel-import-input").addEventListener("change", function (evt) {
  var file = evt.target.files[0];
  if (!file) return;
  var formData = new FormData();
  formData.append("file", file);
  fetch("/api/parse-excel", { method: "POST", body: formData })
    .then(function (resp) {
      return resp.json().then(function (body) {
        if (!resp.ok) throw new Error(body.error || "解析失败");
        return body;
      });
    })
    .then(function (body) {
      if (state.body.length && !confirm("导入会替换当前 Body 里的所有字段，确认继续？")) return;
      state.body = body.body || [];
      var keySet = new Set(state.extraColumns);
      collectExtraColumns(state.body, keySet);
      state.extraColumns = Array.from(keySet);
      fillMissingExtraKeys(state.header, state.extraColumns);
      fillMissingExtraKeys(state.body, state.extraColumns);
      rerender();
      showAlert("已从 Excel 导入 " + state.body.length + " 个字段到 Body", "success");
    })
    .catch(function (e) { showAlert("Excel 导入失败: " + e.message); })
    .then(function () { evt.target.value = ""; });
});

loadTypes()
  .then(function () {
    if (INITIAL_SLUG) {
      state.slug = INITIAL_SLUG;
      return apiFetch("/api/configs/" + encodeURIComponent(INITIAL_SLUG)).then(function (data) {
        applyProtocolDict(data.protocol);
        document.getElementById("goto-parse-btn").href = "/parse?slug=" + encodeURIComponent(INITIAL_SLUG);
      });
    }
    var pending = sessionStorage.getItem("xmlparse:pending_protocol");
    if (pending) {
      sessionStorage.removeItem("xmlparse:pending_protocol");
      applyProtocolDict(JSON.parse(pending));
      return;
    }
    applyProtocolDict({ name: "", version: "", desc: "", header: [], body: [] });
  })
  .then(function () { rerender(); })
  .catch(function (e) { showAlert("加载失败: " + e.message); });
