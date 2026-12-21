// Phase 5: collect the wiring approval payload. No framework; called by the existing submit handler.
(function () {
  "use strict";
  function collect(root) {
    root = root || document.querySelector("[data-wiring-approval]");
    if (!root) { return null; }
    var rows = [], decisions = [];
    root.querySelectorAll(".wiring-approval-row").forEach(function (el) {
      rows.push({device_obs_id: el.dataset.device, row: el.dataset.row,
                 completeness: el.querySelector("[data-completeness]").value});
    });
    root.querySelectorAll("[data-ownership]").forEach(function (el) {
      var v = el.querySelector("[data-owner]").value;
      if (v) { var p = v.split("|"); decisions.push({obs_id: el.dataset.ownership, device_obs_id: p[0], row: p[1]}); }
    });
    var confirm = root.querySelector("[data-wiring-confirm]");
    return {confirmed: !!(confirm && confirm.checked), token: root.querySelector("[data-wiring-token]").value,
            rows: rows, ownership_decisions: decisions};
  }
  window.PanelSightWiringApproval = {collect: collect};
  document.addEventListener("change", function (event) {
    var root = event.target.closest("[data-wiring-approval]");
    if (root && !event.target.matches("[data-wiring-confirm]")) root.querySelector("[data-wiring-confirm]").checked = false;
  });
})();
