window.OAAssays = {
  props: ["refreshKey"],
  data() { return { rows: [], err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    }
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.assays(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      const s = row.status;
      if (row.run_done) return "row-ok";
      if (s === "pending" || s === "running") return "row-warn";
      if (s === "completed" && !row.run_done) return "row-bad";
      if (s === "void" || s === "voided") return "row-bad";
      return "";
    },
    doneLabel(row) {
      if (row.run_done) return "已完结·可触证";
      if (row.status === "completed") return "完成但缺戳·禁证";
      return "未完结·禁证";
    }
  },
  template: `
  <div class="view-assays">
    <div class="view-head">
      <h2 class="section-title">化验台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>sample_code</th><th>status</th><th>cu_pct</th><th>fe_pct</th><th>完结戳</th><th>出证闸</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.sample_code }}</td><td>{{ row.status }}</td><td>{{ row.cu_pct }}</td><td>{{ row.fe_pct }}</td>
            <td>{{ row.stamp_id ? ("戳 #" + row.stamp_id) : "无戳" }}</td><td>{{ doneLabel(row) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/assays · 进度以完结戳为准，不以进度条判完成</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>化验跑次须由化验台完成签字并写完结戳，才算跑次 done。</p>
      <p>跑次未 done 前证栏锁；缺戳的 completed 跑次同样禁止出证。</p>
    </section>
  </div>`
};
