window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["dashboard-view"] = {
  template: `
  <div class="panel">
    <h2>总览</h2>
    <p class="lead">{{ meta.skeleton || "加载中…" }}</p>
    <div class="stats">
      <div class="stat" v-for="s in cards" :key="s.k"><b>{{ s.v }}</b><span>{{ s.l }}</span></div>
    </div>
    <p class="err" v-if="dupCodes">台账异常：{{ dupCodes }} 个屏幕编码存在多行，账实不齐；发布侧将整笔拒写，待裁决。</p>
  </div>`,
  data() { return { meta: {}, cards: [], dupCodes: 0 }; },
  async mounted() {
    const d = await SB.api("/api/dashboard");
    this.meta = d;
    this.dupCodes = d.duplicate_screen_codes || 0;
    this.cards = [
      { k: "screens", l: "屏幕总数", v: d.screens },
      { k: "online", l: "在线屏幕", v: d.online_screens },
      { k: "assets", l: "可播素材", v: d.ready_assets },
      { k: "pubs", l: "正式发布", v: d.official_publications },
      { k: "shadows", l: "待升正影子", v: d.open_shadows },
      { k: "ov", l: "生效覆盖", v: d.active_overrides },
      { k: "dup", l: "重码编码", v: d.duplicate_screen_codes || 0 },
    ];
  }
};
