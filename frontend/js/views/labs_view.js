window.OALabs = {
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
      try { this.rows = await OAApi.labs(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      const s = row.status;
      if (s === "busy") return "row-warn";
      if (s === "calibrating") return "row-bad";
      if (s === "idle") return "row-ok";
      return "";
    },
    handover(row) {
      // 交班附跑次状态表：未完跑次点名禁证。
      return `在检 ${row.running_assays || 0} · 待开 ${row.pending_assays || 0} · 完结 ${row.done_ready_assays || 0} · ${row.delivery_state || "空闲"}`;
    }
  },
  template: `
  <div class="view-labs">
    <div class="view-head">
      <h2 class="section-title">化验台台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>name</th><th>location</th><th>instrument</th><th>status</th><th>台位交割/交班跑次状态</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.name }}</td><td>{{ row.location }}</td><td>{{ row.instrument }}</td><td>{{ row.status }}</td>
            <td>{{ handover(row) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/labs · 交班须附跑次状态表</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>台位交割只认已签完结戳的跑次；未完跑次点名禁证。</p>
      <p>化验班长禁止抢证；跑次出证互斥败方只痕，证册不动。</p>
    </section>
  </div>`
};
