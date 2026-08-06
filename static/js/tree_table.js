(function (global) {
  "use strict";

  var CORE_COLUMNS = [
    { key: "name", label: "字段英文名" },
    { key: "label", label: "字段名" },
    { key: "type", label: "类型" },
    { key: "scale", label: "缩放比例" },
    { key: "unit", label: "单位" },
    { key: "exp", label: "exp" },
    { key: "default", label: "默认值" },
    { key: "skip_parse", label: "不解析" },
    { key: "hidden", label: "不显示" },
    { key: "endian", label: "大小端" },
    { key: "repeat", label: "重复次数" },
    { key: "desc", label: "描述" },
  ];

  function emptyExtra(extraColumns) {
    var extra = {};
    extraColumns.forEach(function (col) { extra[col] = ""; });
    return extra;
  }

  function newField(extraColumns) {
    return {
      kind: "field", name: "new_field", label: "", type: "uint8", scale: 1,
      unit: "", exp: "", default: "0", skip_parse: false, hidden: false,
      endian: 1, desc: [], extra: emptyExtra(extraColumns),
    };
  }

  function newGroup(extraColumns) {
    return {
      kind: "group", name: "new_group", repeat: "1", desc: "",
      extra: emptyExtra(extraColumns), children: [], _expanded: true,
    };
  }

  function cleanNode(node) {
    if (node.kind === "field") {
      var scale = parseFloat(node.scale);
      if (isNaN(scale)) scale = 1;
      return {
        kind: "field", name: node.name, label: node.label || "", type: node.type,
        scale: scale, unit: node.unit || "", exp: node.exp || "",
        default: node.default == null || node.default === "" ? "0" : String(node.default),
        skip_parse: !!node.skip_parse, hidden: !!node.hidden,
        endian: node.endian ? 1 : 0,
        desc: (node.desc || []).map(function (d) { return { key: d.key, value: d.value }; }),
        extra: Object.assign({}, node.extra),
      };
    }
    return {
      kind: "group", name: node.name, repeat: String(node.repeat || "1"),
      desc: node.desc || "", extra: Object.assign({}, node.extra),
      children: node.children.map(cleanNode),
    };
  }

  function walkAll(nodes, fn) {
    nodes.forEach(function (node) {
      fn(node);
      if (node.kind === "group") walkAll(node.children, fn);
    });
  }

  function addColumn(nodes, key) {
    walkAll(nodes, function (node) {
      if (!(key in node.extra)) node.extra[key] = "";
    });
  }

  function removeColumn(nodes, key) {
    walkAll(nodes, function (node) {
      delete node.extra[key];
    });
  }

  function input(value, oninput, extraAttrs) {
    var el = document.createElement("input");
    el.type = "text";
    el.className = "form-control form-control-sm";
    el.value = value == null ? "" : value;
    if (extraAttrs) {
      Object.keys(extraAttrs).forEach(function (k) { el.setAttribute(k, extraAttrs[k]); });
    }
    el.addEventListener("input", function () { oninput(el.value); });
    return el;
  }

  function td(child) {
    var cell = document.createElement("td");
    cell.appendChild(child);
    return cell;
  }

  function disabledCell(text) {
    var cell = document.createElement("td");
    cell.className = "text-muted small-muted";
    cell.textContent = text;
    return cell;
  }

  function descSummary(desc) {
    if (!desc || !desc.length) return "(未设置)";
    return desc.map(function (d) { return d.key + "=" + d.value; }).join(", ");
  }

  function buildDescEditorRow(node, level, extraColumns, rerender) {
    var tr = document.createElement("tr");
    var cell = document.createElement("td");
    cell.colSpan = CORE_COLUMNS.length + extraColumns.length + 1;
    cell.style.paddingLeft = (level * 20 + 24) + "px";

    var table = document.createElement("table");
    table.className = "table table-sm table-borderless mb-1";
    var tbody = document.createElement("tbody");
    (node.desc || []).forEach(function (item, i) {
      var row = document.createElement("tr");
      var keyTd = document.createElement("td");
      keyTd.style.width = "120px";
      keyTd.appendChild(input(item.key, function (v) { item.key = v; }));
      row.appendChild(keyTd);
      var valTd = document.createElement("td");
      valTd.appendChild(input(item.value, function (v) { item.value = v; }));
      row.appendChild(valTd);
      var delTd = document.createElement("td");
      delTd.style.width = "60px";
      var delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-outline-danger";
      delBtn.textContent = "×";
      delBtn.addEventListener("click", function () {
        node.desc.splice(i, 1);
        rerender();
      });
      delTd.appendChild(delBtn);
      row.appendChild(delTd);
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    cell.appendChild(table);

    var addBtn = document.createElement("button");
    addBtn.className = "btn btn-sm btn-outline-primary";
    addBtn.textContent = "+ 添加枚举项";
    addBtn.addEventListener("click", function () {
      if (!node.desc) node.desc = [];
      node.desc.push({ key: "", value: "" });
      rerender();
    });
    cell.appendChild(addBtn);

    tr.appendChild(cell);
    return tr;
  }

  function buildFieldRow(node, level, parentArray, idx, extraColumns, typeOptions, rerender) {
    var tr = document.createElement("tr");

    var nameCell = document.createElement("td");
    nameCell.style.paddingLeft = (level * 20 + 8) + "px";
    nameCell.appendChild(input(node.name, function (v) { node.name = v; }));
    tr.appendChild(nameCell);

    tr.appendChild(td(input(node.label, function (v) { node.label = v; })));

    var typeSel = document.createElement("select");
    typeSel.className = "form-select form-select-sm";
    typeOptions.forEach(function (t) {
      var opt = document.createElement("option");
      opt.value = t;
      opt.textContent = t;
      if (t === node.type) opt.selected = true;
      typeSel.appendChild(opt);
    });
    typeSel.addEventListener("change", function () { node.type = typeSel.value; });
    tr.appendChild(td(typeSel));

    tr.appendChild(td(input(node.scale, function (v) { node.scale = v; }, { type: "number", step: "any" })));
    tr.appendChild(td(input(node.unit, function (v) { node.unit = v; })));
    tr.appendChild(td(input(node.exp, function (v) { node.exp = v; })));
    tr.appendChild(td(input(node.default, function (v) { node.default = v; })));

    var skipCheck = document.createElement("input");
    skipCheck.type = "checkbox";
    skipCheck.className = "form-check-input";
    skipCheck.checked = !!node.skip_parse;
    skipCheck.title = "解析时跳过该字段（仅占位，不出现在结果里）";
    skipCheck.addEventListener("change", function () { node.skip_parse = skipCheck.checked; });
    tr.appendChild(td(skipCheck));

    var hiddenCheck = document.createElement("input");
    hiddenCheck.type = "checkbox";
    hiddenCheck.className = "form-check-input";
    hiddenCheck.checked = !!node.hidden;
    hiddenCheck.title = "解析结果中隐藏该字段（仍会解析）";
    hiddenCheck.addEventListener("change", function () { node.hidden = hiddenCheck.checked; });
    tr.appendChild(td(hiddenCheck));

    var endianSel = document.createElement("select");
    endianSel.className = "form-select form-select-sm";
    [[1, "大端"], [0, "小端"]].forEach(function (pair) {
      var opt = document.createElement("option");
      opt.value = pair[0];
      opt.textContent = pair[1];
      if (pair[0] === (node.endian ? 1 : 0)) opt.selected = true;
      endianSel.appendChild(opt);
    });
    endianSel.addEventListener("change", function () { node.endian = parseInt(endianSel.value, 10); });
    tr.appendChild(td(endianSel));

    tr.appendChild(disabledCell("-"));

    var descTd = document.createElement("td");
    var descBtn = document.createElement("button");
    descBtn.className = "btn btn-sm btn-outline-secondary";
    descBtn.textContent = descSummary(node.desc) + (node._descExpanded ? " ▲" : " ▼");
    descBtn.addEventListener("click", function () {
      node._descExpanded = !node._descExpanded;
      rerender();
    });
    descTd.appendChild(descBtn);
    tr.appendChild(descTd);

    extraColumns.forEach(function (col) {
      tr.appendChild(td(input(node.extra[col], function (v) { node.extra[col] = v; })));
    });

    var delBtn = document.createElement("button");
    delBtn.className = "btn btn-sm btn-outline-danger";
    delBtn.textContent = "删除";
    delBtn.addEventListener("click", function () {
      parentArray.splice(idx, 1);
      rerender();
    });
    tr.appendChild(td(delBtn));
    return tr;
  }

  function buildGroupRow(node, level, parentArray, idx, extraColumns, rerender) {
    var tr = document.createElement("tr");
    tr.className = "tree-row-group";

    var nameCell = document.createElement("td");
    nameCell.style.paddingLeft = (level * 20) + "px";
    var toggle = document.createElement("span");
    toggle.className = "tree-toggle";
    toggle.textContent = node._expanded === false ? "▶" : "▼";
    toggle.addEventListener("click", function () {
      node._expanded = node._expanded === false ? true : false;
      rerender();
    });
    nameCell.appendChild(toggle);
    nameCell.appendChild(input(node.name, function (v) { node.name = v; }));
    tr.appendChild(nameCell);

    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("分组"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(td(input(node.repeat, function (v) { node.repeat = v; }, { placeholder: "3 或 ref:字段名" })));
    tr.appendChild(td(input(node.desc, function (v) { node.desc = v; })));

    extraColumns.forEach(function (col) {
      tr.appendChild(td(input(node.extra[col], function (v) { node.extra[col] = v; })));
    });

    var delBtn = document.createElement("button");
    delBtn.className = "btn btn-sm btn-outline-danger";
    delBtn.textContent = "删除";
    delBtn.addEventListener("click", function () {
      parentArray.splice(idx, 1);
      rerender();
    });
    tr.appendChild(td(delBtn));
    return tr;
  }

  function buildAddRow(nodes, level, extraColumns, typeOptions, rerender) {
    var tr = document.createElement("tr");
    var cell = document.createElement("td");
    cell.colSpan = CORE_COLUMNS.length + extraColumns.length + 1;
    cell.style.paddingLeft = (level * 20) + "px";

    var addFieldBtn = document.createElement("button");
    addFieldBtn.className = "btn btn-sm btn-outline-primary me-2";
    addFieldBtn.textContent = "+ 添加字段";
    addFieldBtn.addEventListener("click", function () {
      nodes.push(newField(extraColumns));
      rerender();
    });
    cell.appendChild(addFieldBtn);

    var addGroupBtn = document.createElement("button");
    addGroupBtn.className = "btn btn-sm btn-outline-secondary";
    addGroupBtn.textContent = "+ 添加分组";
    addGroupBtn.addEventListener("click", function () {
      nodes.push(newGroup(extraColumns));
      rerender();
    });
    cell.appendChild(addGroupBtn);

    tr.appendChild(cell);
    return tr;
  }

  function buildRows(nodes, level, extraColumns, typeOptions, rerender, rows) {
    nodes.forEach(function (node, idx) {
      if (node.kind === "field") {
        rows.push(buildFieldRow(node, level, nodes, idx, extraColumns, typeOptions, rerender));
        if (node._descExpanded) {
          rows.push(buildDescEditorRow(node, level, extraColumns, rerender));
        }
      } else {
        rows.push(buildGroupRow(node, level, nodes, idx, extraColumns, rerender));
        if (node._expanded !== false) {
          buildRows(node.children, level + 1, extraColumns, typeOptions, rerender, rows);
          rows.push(buildAddRow(node.children, level + 1, extraColumns, typeOptions, rerender));
        }
      }
    });
  }

  function renderSection(container, nodes, extraColumns, typeOptions, onChange, onRemoveColumn) {
    function rerender() {
      renderSection(container, nodes, extraColumns, typeOptions, onChange, onRemoveColumn);
      if (onChange) onChange();
    }

    container.innerHTML = "";
    var table = document.createElement("table");
    table.className = "table table-bordered table-sm tree-table";
    var thead = document.createElement("thead");
    var headRow = document.createElement("tr");
    CORE_COLUMNS.forEach(function (col) {
      var th = document.createElement("th");
      th.textContent = col.label;
      headRow.appendChild(th);
    });
    extraColumns.forEach(function (col) {
      var th = document.createElement("th");
      th.textContent = col + " ";
      var delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-outline-danger";
      delBtn.textContent = "×";
      delBtn.title = "删除该列";
      delBtn.addEventListener("click", function () {
        if (onRemoveColumn) onRemoveColumn(col);
      });
      th.appendChild(delBtn);
      headRow.appendChild(th);
    });
    headRow.appendChild(document.createElement("th"));
    thead.appendChild(headRow);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    var rows = [];
    buildRows(nodes, 0, extraColumns, typeOptions, rerender, rows);
    rows.forEach(function (row) { tbody.appendChild(row); });
    tbody.appendChild(buildAddRow(nodes, 0, extraColumns, typeOptions, rerender));
    table.appendChild(tbody);

    container.appendChild(table);
  }

  global.TreeTable = { renderSection: renderSection, addColumn: addColumn, removeColumn: removeColumn, cleanNode: cleanNode };
})(window);
