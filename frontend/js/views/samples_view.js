window.OASamples = {
  props: ["refreshKey"],
  data() { return { rows: [], runs: [], err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    runsBySample() {
      const m = {};
      for (const r of this.runs) {
        m[r.sample_id] = m[r.sample_id] || [];
        m[r.sample_id].push(r);
      }
      return m;
    }
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try {
        const [rows, runs] = await Promise.all([OAApi.samples(), OAApi.assays()]);
        this.rows = rows; this.runs = runs; this.err = "";
      }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    runState(row) {
      const runs = this.runsBySample[row.id] || [];
      if (!runs.length) return "无跑次";
      const done = runs.filter((r) => r.run_done).length;
      const open = runs.filter((r) => r.status === "pending" || r.status === "running").length;
      if (done === runs.length) return "跑次全部完结";
      return `跑次 ${done}/${runs.length} 完结${open ? ` · ${open} 在检` : ""}`;
    },
    gradeGate(row) {
      // 封样页只读展示出证闸：跑次未 done 前证栏锁。
      const runs = this.runsBySample[row.id] || [];
      if (!runs.some((r) => r.run_done)) return "证栏锁·未完结";
      if (runs.some((r) => r.status === "pending" || r.status === "running")) return "证栏锁·有在检";
      return "完结可出证";
    },
    gateClass(row) {
      return this.gradeGate(row).startsWith("完结") ? "row-ok" : "row-warn";
    },
    rowClass(row) {
      const s = row.status;
      if (s === "sealed" || s === "locked" || s === "posted" || s === "released") return "row-ok";
      if (s === "draft" || s === "open" || s === "running") return "row-warn";
      if (s === "rejected" || s === "voided") return "row-bad";
      return "";
    }
  },
  template: `
  <div class="view-samples">
    <div class="view-head">
      <h2 class="section-title">封样台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>lot_code</th><th>status</th><th>weight_kg</th><th>跑次完结态</th><th>出证闸</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.lot_code }}</td><td>{{ row.status }}</td><td>{{ row.weight_kg }}</td>
            <td>{{ runState(row) }}</td><td>{{ gradeGate(row) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/samples + /api/assays · 跑次 done 前证栏锁</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位。</p>
      <p>化验跑次未完结（未签完结戳）禁止出证；证册正式行保持空白。</p>
    </section>
  </div>`
};
