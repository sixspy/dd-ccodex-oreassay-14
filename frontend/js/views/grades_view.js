window.OAGrades = {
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
      try { this.rows = await OAApi.grades(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      if (row.status === "voided") return "row-bad";
      if (row.cert_kind === "official" && !row.run_done) return "row-bad";
      if (row.cert_kind === "shadow") return "row-warn";
      if (row.cert_kind === "official" && row.run_done) return "row-ok";
      return "";
    },
    runLabel(row) {
      if (!row.run_code) return "未绑跑次";
      if (row.run_done) return "跑次完结·联查通过";
      return "跑次未完结·证栏锁";
    }
  },
  template: `
  <div class="view-grades">
    <div class="view-head">
      <h2 class="section-title">品位证台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>sample_code</th><th>cert_kind</th><th>cu_grade</th><th>status</th><th>run_code</th><th>跑次完结联查</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.sample_code }}</td><td>{{ row.cert_kind }}</td><td>{{ row.cu_grade }}</td><td>{{ row.status }}</td>
            <td>{{ row.run_code || "—" }}</td><td>{{ runLabel(row) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/grades · 正式证须绑定跑次完结戳</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>化验跑次未完结禁止出证：正式证行须与跑次完结戳双写联查通过。</p>
      <p>出证意图只落影子证草案，正式证区零改，待跑次 done 后原子升正。</p>
    </section>
  </div>`
};
