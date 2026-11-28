window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["history-view"] = {
  template: `
  <div class="panel">
    <h2>变更历史</h2>
    <p class="lead">发布、撤屏、覆盖与台账变更同源可追溯。拒写（编码冲突）同样留痕，只记失败不记成功。</p>
    <table>
      <thead><tr><th>ID</th><th>实体</th><th>动作</th><th>详情</th><th>操作者</th></tr></thead>
      <tbody>
        <tr v-for="h in items" :key="h.id" :class="{ conflict: h.action === 'code_conflict' }">
          <td>{{ h.id }}</td><td>{{ h.entity_kind }}#{{ h.entity_id }}</td>
          <td><span class="badge" :class="h.action === 'code_conflict' ? 'bad' : ''">{{ h.action_label }}</span></td>
          <td>{{ h.detail }}</td><td>{{ h.actor }}</td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() { return { items: [] }; },
  async mounted() {
    const label = { code_conflict: "编码冲突·拒写" };
    this.items = (await SB.api("/api/history")).items.map(h => ({
      ...h, action_label: label[h.action] || h.action
    }));
  }
};
