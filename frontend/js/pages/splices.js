/* 缫丝茧检台 · 捻接台（认单门闩：只接收据联查的正式切断落绪） */
(function () {
  const api = "/api/splices";
  const title = "捻接台";
  async function refresh() {
    const rows = await SR.get(api);
    SR.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await SR.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  function bind() {
    SR.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => SR.flash(e, true));
    document.getElementById("btn-eligible").onclick = async () => {
      const brush = document.getElementById("eligible-brush").value.trim();
      const box = document.getElementById("eligible-box");
      if (!brush) { SR.flash(new Error("请输入 brush_no"), true); return; }
      try {
        const data = await SR.get("/api/drops/eligible?brush_no=" + encodeURIComponent(brush));
        const items = data.items || [];
        if (!items.length) {
          box.innerHTML = '<p class="muted">无收据联查的正式切断落绪：禁止认单（防假绿）</p>';
          return;
        }
        SR.renderTable(box, items, ["id", "drop_no", "brush_no", "breaks_n", "receipt_result_code"]);
      } catch (ex) { box.textContent = ex.message || String(ex); }
    };
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await SR.post(api, body);
        SR.flash(title + "已写入（认单经收据联查门闩）", false);
        e.target.reset();
        await refresh();
      } catch (ex) { SR.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await SR.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        SR.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { SR.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await SR.boot(title); await refresh(); }
      catch (e) { SR.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
