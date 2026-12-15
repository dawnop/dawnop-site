<script setup>
// Drop 和 Paste 共用页面骨架，视觉与后台一致（令牌见 assets/admin.css 的 .tool-page）。
defineProps({ name: { type: String, required: true } })
</script>

<template>
  <div class="tool-page">
    <header class="tool-header">
      <div class="tool-header-inner">
        <span class="tool-brand">
          <img src="/logo.svg" alt="" width="24" height="24" />
          <span>dawnop</span><span class="tool-name">{{ name }}</span>
        </span>
        <slot name="nav" />
      </div>
    </header>
    <main class="tool-main"><slot /></main>
  </div>
</template>

<style>
.tool-page {
  --tool-panel-padding: 24px;
  --tool-heading-gap: 20px;
  min-height: 100dvh;
  background: var(--layout-bg);
  color: var(--fg);
}
/* 顶栏同后台：白底、56px、底部分隔线 */
.tool-header {
  height: 56px;
  padding: 0 20px;
  background: var(--container);
  border-bottom: 1px solid var(--border);
}
.tool-header-inner {
  max-width: 960px;
  height: 100%;
  margin: 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.tool-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-size: 1.05rem;
  font-weight: 700;
  color: var(--fg);
  white-space: nowrap;
}
.tool-brand img {
  flex: none;
}
.tool-brand .tool-name {
  font-weight: 400;
  color: var(--muted);
}
.tool-main {
  width: 100%;
  max-width: 960px;
  margin: 0 auto;
  padding: 20px clamp(14px, 2.2vw, 28px) 32px;
}
.tool-page .tool-heading {
  margin: 0;
  font-size: 22px;
  line-height: 1.4;
  font-weight: 600;
  letter-spacing: -0.4px;
  color: var(--fg);
  overflow-wrap: anywhere;
}
.tool-page .tool-panel {
  background: var(--container);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-card);
}
.tool-page .tool-primary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  padding: 8px 15px;
  border: 0;
  border-radius: var(--el-border-radius-base);
  background: var(--accent);
  color: #fff;
  font: inherit;
  font-size: 14px;
  line-height: 1;
  text-decoration: none;
  cursor: pointer;
}
.tool-page .tool-primary:hover {
  background: var(--accent-hover);
}
.tool-page .tool-primary:disabled {
  background: var(--el-color-primary-light-5);
  cursor: not-allowed;
}
.tool-page .tool-state {
  max-width: 540px;
  margin: 24px auto 0;
  padding: 40px 32px;
  text-align: center;
}
.tool-state h1,
.tool-state h2 {
  margin: 0 0 12px;
  font-size: 18px;
  font-weight: 600;
  line-height: 1.4;
  overflow-wrap: anywhere;
}
.tool-state p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  overflow-wrap: anywhere;
}
.tool-state > a,
.tool-state > .el-button {
  margin-top: 22px;
}
.tool-state > .el-icon {
  display: block;
  margin: 28px auto 18px;
  font-size: 42px;
  color: var(--accent);
}
.tool-page a:focus-visible,
.tool-page button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
}
@media (max-width: 760px) {
  .tool-page {
    --tool-panel-padding: 16px;
    --tool-heading-gap: 16px;
  }
  .tool-header {
    padding: 0 12px;
  }
  .tool-main {
    padding: 14px 14px 24px;
  }
  .tool-page .tool-state {
    margin-top: 16px;
    padding: 32px 20px;
  }
}
@media (max-width: 380px) {
  .tool-page {
    --tool-panel-padding: 14px;
  }
  .tool-header-inner {
    gap: 12px;
  }
}
</style>
