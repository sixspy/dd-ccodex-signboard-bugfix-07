window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["screens-view"] = {
  template: `
  <div>
    <div class="panel">
      <h2>屏幕台账</h2>
      <p class="lead">物理终端绑定分区、分辨率与在线状态。屏幕编码在正式台册内唯一。</p>
      <div class="row-form">
        <input v-model="form.code" placeholder="编码 如 scr_lobby_main" />
        <input v-model="form.title" placeholder="标题" />
        <select v-model="form.zone_code">
          <option v-for="z in zones" :key="z.id" :value="z.code">{{ z.code }} · {{ z.title }}</option>
        </select>
        <select v-model="form.status">
          <option value="online">在线</option>
          <option value="offline">离线</option>
          <option value="maintenance">维保</option>
        </select>
        <button class="primary" @click="create">登记屏幕</button>
      </div>
      <p class="err" v-if="error">{{ error }}</p>
      <p v-if="msg">{{ msg }}</p>
      <p class="err" v-if="dupCodes.length">
        台账异常：编码 {{ dupCodes.join("、") }} 出现多行，账实不齐；发布侧将整笔拒写，待裁决。
      </p>
    </div>
    <div class="panel">
      <table>
        <thead><tr><th>编码</th><th>标题</th><th>分区</th><th>分辨率</th><th>状态</th><th>风险</th></tr></thead>
        <tbody>
          <tr v-for="s in items" :key="s.id" :class="{ dup: dupSet[s.code] }">
            <td>{{ s.code }}<span class="badge bad" v-if="dupSet[s.code]">重码</span></td>
            <td>{{ s.title }}</td><td>{{ s.zone_title }}</td>
            <td>{{ s.resolution }}</td>
            <td><span class="badge" :class="s.status==='online'?'':(s.status==='maintenance'?'bad':'warn')">{{ s.status_label }}</span></td>
            <td>{{ s.risk_level }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`,
  data() {
    return {
      items: [], zones: [], error: "", msg: "",
      form: { code: "", title: "", zone_code: "", status: "offline" }
    };
  },
  computed: {
    dupCodes() {
      const seen = {}, dups = new Set();
      for (const s of this.items) {
        if (seen[s.code]) dups.add(s.code); else seen[s.code] = true;
      }
      return [...dups];
    },
    dupSet() {
      return Object.fromEntries(this.dupCodes.map(c => [c, true]));
    }
  },
  async mounted() { await this.reload(); },
  methods: {
    async reload() {
      this.zones = (await SB.api("/api/zones")).items;
      if (!this.form.zone_code && this.zones.length) this.form.zone_code = this.zones[0].code;
      this.items = (await SB.api("/api/screens")).items;
    },
    async create() {
      this.error = ""; this.msg = "";
      try {
        const r = await SB.api("/api/screens", { method: "POST", body: JSON.stringify(this.form) });
        this.msg = "已登记 " + r.code + "（id=" + r.id + "）";
        this.form.code = ""; this.form.title = "";
        await this.reload();
      } catch (e) { this.error = e.message; }
    }
  }
};
