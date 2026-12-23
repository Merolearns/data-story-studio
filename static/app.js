// Theme toggle, persisted across visits.
(function () {
  var toggle = document.getElementById("theme-toggle");
  function label() {
    if (toggle) {
      toggle.textContent = document.documentElement.dataset.theme === "dark" ? "Light" : "Dark";
    }
  }
  if (toggle) {
    label();
    toggle.addEventListener("click", function () {
      var next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      localStorage.setItem("dss-theme", next);
      label();
    });
  }
})();

// Story builder: HTML5 drag-and-drop reordering. The new order is saved
// on drop via the JSON reorder endpoint; up/down buttons are the fallback.
(function () {
  var list = document.getElementById("block-list");
  if (!list) return;
  var storyId = list.dataset.storyId;
  var csrf = list.dataset.csrf;
  var dragged = null;

  function blocks() {
    return Array.prototype.slice.call(list.querySelectorAll(".story-block"));
  }

  blocks().forEach(function (el) {
    el.addEventListener("dragstart", function () {
      dragged = el;
      el.classList.add("dragging");
    });
    el.addEventListener("dragend", function () {
      el.classList.remove("dragging");
      blocks().forEach(function (b) { b.classList.remove("drag-over"); });
    });
    el.addEventListener("dragover", function (e) {
      e.preventDefault();
      if (dragged && dragged !== el) el.classList.add("drag-over");
    });
    el.addEventListener("dragleave", function () {
      el.classList.remove("drag-over");
    });
    el.addEventListener("drop", function (e) {
      e.preventDefault();
      if (!dragged || dragged === el) return;
      var items = blocks();
      var from = items.indexOf(dragged);
      var to = items.indexOf(el);
      if (from < to) {
        el.parentNode.insertBefore(dragged, el.nextSibling);
      } else {
        el.parentNode.insertBefore(dragged, el);
      }
      saveOrder();
    });
  });

  function saveOrder() {
    var order = blocks().map(function (el) {
      return parseInt(el.dataset.index, 10);
    });
    // Renumber data-index so a second drag starts from the saved order.
    fetch("/stories/" + storyId + "/reorder", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({order: order, csrf_token: csrf})
    }).then(function (resp) {
      if (resp.ok) {
        blocks().forEach(function (el, i) { el.dataset.index = String(i); });
      } else {
        window.location.reload();
      }
    }).catch(function () { window.location.reload(); });
  }
})();
