// Editable tree-table renderer for the protocol Header/Body field editor.
// A "section" is state.header or state.body: an array of field/group nodes.
// Groups may nest arbitrarily; state.extraColumns holds the list of custom
// attribute columns shared across the whole protocol (both sections).

var TreeTable = (function () {
  var CORE_COLUMNS = [
    { key: "name", label: "名称" },
    { key: "type", label: "类型" },
    { key: "length", label: "长度" },
    { key: "unit", label: "单位" },
    { key: "endian", label: "字节序" },
    { key: "repeat", label: "重复次数" },
    { key: "desc", label: "说明" },
    { key: "visible", label: "展示" },
  ];

  function emptyExtra(extraColumns) {
    var extra = {};
    extraColumns.forEach(function (c) { extra[c] = ""; });
    return extra;
  }

  function newField(extraColumns) {
    return { kind: "field", name: "new_field", type: "hex", length: 1, unit: "byte", endian: "", desc: "", visible: true, extra: emptyExtra(extraColumns) };
  }

  function newGroup(extraColumns) {
    return { kind: "group", name: "new_group", repeat: "1", desc: "", extra: emptyExtra(extraColumns), children: [], _expanded: true };
  }

  function walkAll(state, fn) {
    function walk(nodes) {
      nodes.forEach(function (n) {
        fn(n);
        if (n.kind === "group") walk(n.children);
      });
    }
    walk(state.header);
    walk(state.body);
  }

  function addColumn(state, key) {
    if (!key || state.extraColumns.indexOf(key) !== -1) return;
    state.extraColumns.push(key);
    walkAll(state, function (n) { n.extra[key] = ""; });
  }

  function removeColumn(state, key) {
    var idx = state.extraColumns.indexOf(key);
    if (idx === -1) return;
    state.extraColumns.splice(idx, 1);
    walkAll(state, function (n) { delete n.extra[key]; });
  }

  function cleanNode(node) {
    if (node.kind === "field") {
      return {
        kind: "field", name: node.name, type: node.type,
        length: parseInt(node.length, 10) || 0, unit: node.unit || "byte",
        endian: node.endian || "",
        desc: node.desc || "", visible: node.visible !== false,
        extra: Object.assign({}, node.extra),
      };
    }
    return {
      kind: "group", name: node.name, repeat: String(node.repeat || "1"),
      desc: node.desc || "", extra: Object.assign({}, node.extra),
      children: node.children.map(cleanNode),
    };
  }

  function input(value, oninput, extraAttrs) {
    var el = document.createElement("input");
    el.className = "form-control form-control-sm";
    el.value = value == null ? "" : value;
    if (extraAttrs) Object.keys(extraAttrs).forEach(function (k) { el.setAttribute(k, extraAttrs[k]); });
    el.addEventListener("input", function () { oninput(el.value); });
    return el;
  }

  function td(children) {
    var cell = document.createElement("td");
    if (Array.isArray(children)) children.forEach(function (c) { cell.appendChild(c); });
    else cell.appendChild(children);
    return cell;
  }

  function disabledCell(text) {
    var span = document.createElement("span");
    span.className = "small-muted";
    span.textContent = text || "-";
    return td(span);
  }

  function buildFieldRow(node, level, parentArray, idx, extraColumns, typeOptions, rerender) {
    var tr = document.createElement("tr");
    var nameCell = document.createElement("td");
    nameCell.style.paddingLeft = (level * 20 + 8) + "px";
    nameCell.appendChild(input(node.name, function (v) { node.name = v; }));
    tr.appendChild(nameCell);

    var typeSel = document.createElement("select");
    typeSel.className = "form-select form-select-sm";
    typeOptions.forEach(function (t) {
      var opt = document.createElement("option");
      opt.value = t; opt.textContent = t;
      if (t === node.type) opt.selected = true;
      typeSel.appendChild(opt);
    });
    typeSel.addEventListener("change", function () { node.type = typeSel.value; });
    tr.appendChild(td(typeSel));

    tr.appendChild(td(input(node.length, function (v) { node.length = parseInt(v, 10) || 0; }, { type: "number", min: "0" })));

    var unitSel = document.createElement("select");
    unitSel.className = "form-select form-select-sm";
    [["byte", "字节"], ["bit", "位"]].forEach(function (pair) {
      var opt = document.createElement("option");
      opt.value = pair[0]; opt.textContent = pair[1];
      if (pair[0] === (node.unit || "byte")) opt.selected = true;
      unitSel.appendChild(opt);
    });
    unitSel.addEventListener("change", function () { node.unit = unitSel.value; });
    tr.appendChild(td(unitSel));

    var endianSel = document.createElement("select");
    endianSel.className = "form-select form-select-sm";
    [["", "-"], ["big", "big"], ["little", "little"]].forEach(function (pair) {
      var opt = document.createElement("option");
      opt.value = pair[0]; opt.textContent = pair[1];
      if (pair[0] === (node.endian || "")) opt.selected = true;
      endianSel.appendChild(opt);
    });
    endianSel.addEventListener("change", function () { node.endian = endianSel.value; });
    tr.appendChild(td(endianSel));

    tr.appendChild(disabledCell("-"));
    tr.appendChild(td(input(node.desc, function (v) { node.desc = v; })));

    var visibleCheck = document.createElement("input");
    visibleCheck.type = "checkbox";
    visibleCheck.className = "form-check-input";
    visibleCheck.checked = node.visible !== false;
    visibleCheck.title = "是否在解析结果中展示该字段";
    visibleCheck.addEventListener("change", function () { node.visible = visibleCheck.checked; });
    tr.appendChild(td(visibleCheck));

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

    tr.appendChild(disabledCell("分组"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(td(input(node.repeat, function (v) { node.repeat = v; }, { placeholder: "3 或 ref:字段名" })));
    tr.appendChild(td(input(node.desc, function (v) { node.desc = v; })));
    tr.appendChild(disabledCell("-"));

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

  function buildAddRow(targetArray, level, extraColumns, typeOptions, rerender) {
    var tr = document.createElement("tr");
    var cell = document.createElement("td");
    cell.colSpan = CORE_COLUMNS.length + extraColumns.length + 1;
    cell.style.paddingLeft = (level * 20 + 8) + "px";

    var addFieldBtn = document.createElement("button");
    addFieldBtn.className = "btn btn-sm btn-outline-primary me-2 my-1";
    addFieldBtn.textContent = "+ 字段";
    addFieldBtn.addEventListener("click", function () {
      targetArray.push(newField(extraColumns));
      rerender();
    });

    var addGroupBtn = document.createElement("button");
    addGroupBtn.className = "btn btn-sm btn-outline-secondary my-1";
    addGroupBtn.textContent = "+ 分组";
    addGroupBtn.addEventListener("click", function () {
      targetArray.push(newGroup(extraColumns));
      rerender();
    });

    cell.appendChild(addFieldBtn);
    cell.appendChild(addGroupBtn);
    tr.appendChild(cell);
    return tr;
  }

  function buildRows(nodes, level, extraColumns, typeOptions, rerender, rows) {
    nodes.forEach(function (node, idx) {
      if (node.kind === "field") {
        rows.push(buildFieldRow(node, level, nodes, idx, extraColumns, typeOptions, rerender));
      } else {
        rows.push(buildGroupRow(node, level, nodes, idx, extraColumns, rerender));
        if (node._expanded !== false) {
          buildRows(node.children, level + 1, extraColumns, typeOptions, rerender, rows);
          rows.push(buildAddRow(node.children, level + 1, extraColumns, typeOptions, rerender));
        }
      }
    });
  }

  function renderSection(container, sectionArray, state, rerender, typeOptions) {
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
    state.extraColumns.forEach(function (col) {
      var th = document.createElement("th");
      th.textContent = col + " ";
      var delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-link text-danger p-0";
      delBtn.textContent = "×";
      delBtn.title = "删除该列";
      delBtn.addEventListener("click", function () {
        if (!confirm("确认删除自定义列 \"" + col + "\"？此操作会移除所有行中该列的值。")) return;
        removeColumn(state, col);
        rerender();
      });
      th.appendChild(delBtn);
      headRow.appendChild(th);
    });
    var actionsTh = document.createElement("th");
    actionsTh.textContent = "操作";
    headRow.appendChild(actionsTh);
    thead.appendChild(headRow);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    var rows = [];
    buildRows(sectionArray, 0, state.extraColumns, typeOptions, rerender, rows);
    rows.forEach(function (r) { tbody.appendChild(r); });
    tbody.appendChild(buildAddRow(sectionArray, 0, state.extraColumns, typeOptions, rerender));
    table.appendChild(tbody);
    container.appendChild(table);
  }

  return {
    renderSection: renderSection,
    addColumn: addColumn,
    removeColumn: removeColumn,
    cleanNode: cleanNode,
  };
})();
