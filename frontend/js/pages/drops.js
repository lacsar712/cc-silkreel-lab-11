/* 缫丝茧检台 · 切断落绪（幂等写口，三面同键） */
(function () {
  const api = "/api/drops";
  const title = "切断落绪";

  function renderReceipts(box, receipts) {
    if (!receipts || !receipts.length) {
      box.innerHTML = '<p class="muted">无收据：该键尚无登记（无收据的看似成功禁止）</p>';
      return;
    }
    const rows = receipts.map((r) => {
      const replay = (r.result_code === "REPLAY_REJECTED" || r.result_code === "REPLAY_SHADOW");
      const cls = replay ? "chip warn" : "chip ok";
      const target = r.official_row_id != null ? ("正式行#" + r.official_row_id)
        : (r.shadow_row_id != null ? ("影子行#" + r.shadow_row_id) : "—");
      return "<tr>" +
        `<td>${r.id}</td><td><span class="${cls}">${r.result_code}</span></td>` +
        `<td>${r.attempt_no}</td><td>${r.lane}</td><td>${target}</td>` +
        `<td class="muted">${r.reject_reason || ""}</td><td class="muted">${r.created_at || ""}</td>` +
        "</tr>";
    }).join("");
    box.innerHTML = "<table><thead><tr><th>收据id</th><th>结果码</th><th>尝试</th><th>轨</th><th>联到</th><th>拒因</th><th>时间</th></tr></thead><tbody>"
      + rows + "</tbody></table>";
  }

  async function refresh() {
    const rows = await SR.get(api);
    const items = rows.items || [];
    SR.renderTable(document.getElementById("data-table"), items,
      ["id", "drop_no", "brush_no", "breaks_n", "status", "receipt_backed", "note"]);
    const sum = await SR.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  function bind() {
    SR.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => SR.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        const resp = await SR.post(api, body);
        const code = (resp.receipt && resp.receipt.result_code) || resp.result_code || "";
        if (resp.idempotent) {
          SR.flash(title + "重放已幂等拦截：" + code + "（正式行未双增，收据 id=" + (resp.receipt && resp.receipt.id) + "）", false);
        } else {
          SR.flash(title + "已登记：" + code + "（正式行+收据同事务）", false);
        }
        e.target.reset();
        await refresh();
      } catch (ex) { SR.flash(ex, true); }
    };
    document.getElementById("btn-detail").onclick = async () => {
      const key = document.getElementById("detail-drop-no").value.trim();
      const box = document.getElementById("detail-box");
      if (!key) { SR.flash(new Error("请输入 drop_no"), true); return; }
      try {
        const data = await SR.get(api + "/receipts?drop_no=" + encodeURIComponent(key));
        box.textContent = JSON.stringify(data.detail, null, 2);
      } catch (ex) { box.textContent = ex.message || String(ex); }
    };
    document.getElementById("btn-receipts").onclick = async () => {
      const key = document.getElementById("receipt-drop-no").value.trim();
      const box = document.getElementById("receipts-box");
      if (!key) { SR.flash(new Error("请输入 drop_no"), true); return; }
      try {
        const data = await SR.get(api + "/receipts?drop_no=" + encodeURIComponent(key));
        renderReceipts(box, data.receipts);
      } catch (ex) { box.textContent = ex.message || String(ex); }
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
