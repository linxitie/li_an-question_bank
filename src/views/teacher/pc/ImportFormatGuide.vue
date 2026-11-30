<template>
  <div class="guide-page">
    <header class="guide-head">
      <div>
        <p class="guide-kicker">教师端 · 题目导入</p>
        <h1>导入格式说明书</h1>
        <p class="guide-sub">
          按本说明排版，导入时系统才能逐题对上题干、选项、答案与解析。
          第一次使用建议先读「一、通用规则」和「五、导入体检」。
        </p>
      </div>
      <a class="guide-back" href="#/teacher/questions">返回题目管理</a>
    </header>

    <main class="guide-main">
      <section class="guide-card">
        <h2>一、通用规则（三种导入方式都适用）</h2>
        <ul>
          <li><strong>一题一段：</strong>每道题从题号开始，题干、选项、答案、解析按顺序排，不要插入无关的页眉页脚。</li>
          <li><strong>题号连续：</strong>用「1.」「2.」「第1题」等统一写法；同一份文档内不要混用多套编号。</li>
          <li><strong>标题对应：</strong>题目卷与答案卷的文件名要能一一对应，例如「2023年A卷_题本.pdf」对「2023年A卷_答案.pdf」。</li>
          <li><strong>不要用图片代替文字：</strong>题干、选项、答案尽量是可选中的文字；公式、几何图、表格可保留为图片。</li>
          <li><strong>支持格式：</strong>批量导入支持 .docx / .pdf / .xlsx / .xls / .csv；分离导入额外支持 .txt；图片导入支持 .jpg / .png / .bmp。</li>
        </ul>
      </section>

      <section class="guide-card">
        <h2>二、合并导入（题目和答案在同一份文档）</h2>
        <p>适合一份文件里既有题目又有答案的试卷。系统按题号把答案归到对应题目，<strong>题号错一位，整份答案都会漂移</strong>。</p>
        <pre class="guide-sample">1. 题干内容……
A. 选项一
B. 选项二
C. 选项三
D. 选项四
答案：B
解析：……

2. 下一题题干……
A. ……
答案：A
解析：……</pre>
        <ul>
          <li>答案必须写在该题题干/选项之后、下一题题号之前。</li>
          <li>答案统一用「答案：」「参考答案：」开头；解析统一用「解析：」「答案解析：」「文章分析：」开头。</li>
          <li>申论/写作题没有 ABCD 选项，答案与解析仍按题号对应；不要把范文整段放进「答案」而让「解析」为空。</li>
        </ul>
      </section>

      <section class="guide-card">
        <h2>三、分离导入（题目文档 + 答案文档）</h2>
        <p>题本和答案分成两个文件时使用。两份文件的<strong>题号必须完全一致</strong>，系统按题号配对，不按段落顺序猜。</p>
        <div class="guide-grid">
          <div>
            <h3>题目文档</h3>
            <pre class="guide-sample">1. 题干……
A. ……
B. ……
C. ……
D. ……

2. 题干……</pre>
          </div>
          <div>
            <h3>答案文档</h3>
            <pre class="guide-sample">1. B
解析：……

2. A
解析：……</pre>
          </div>
        </div>
        <ul>
          <li>答案文档可以只有答案和解析，但题号不能缺、不能跳号。</li>
          <li>如果题本从「1」开始、答案从「2」开始，系统会判为缺第 1 题并阻断，不会自动顺移。</li>
          <li>两份文件的标题、年份、省份、卷别要一致，避免把 A 卷题本配到 B 卷答案。</li>
        </ul>
      </section>

      <section class="guide-card">
        <h2>四、图片导入与行内小图</h2>
        <ul>
          <li>图片导入适合扫描页、截图题；请保证文字清晰、页面摆正、不要强反光。</li>
          <li>题干里的小图（数字、公式、符号）会先尝试 OCR 转文字；<strong>只有高置信的纯文字才替换</strong>，公式、分数、几何图仍保留原图，避免识别错后写进题库。</li>
          <li>如果小图没有被转成文字，不影响导入；可在预览里手工补录，或把原图保留在题面中。</li>
          <li>图片题也必须有题干、答案、解析；缺一项就会进入「导入体检」的异常清单。</li>
        </ul>
      </section>

      <section class="guide-card">
        <h2>五、导入体检与异常定位</h2>
        <p>解析完成后，页面顶部会出现「导入体检」。每条异常都对应具体题号，点击可直接滚到那张预览卡。</p>
        <table class="guide-table">
          <thead>
            <tr><th>提示</th><th>含义</th><th>处理</th></tr>
          </thead>
          <tbody>
            <tr><td>选项少于 2 个</td><td>选择题没有识别到选项，或选项排版不合法</td><td>检查选项是否用 A. / B. 开头，是否被放在表格/文本框里</td></tr>
            <tr><td>答案为空</td><td>该题没有答案，或答案标题写法未被识别</td><td>补「答案：」；分离导入时检查答案卷题号</td></tr>
            <tr><td>解析为空</td><td>只有答案，没有解析段</td><td>补「解析：」「文章分析：」等标题</td></tr>
            <tr><td>配图文件不存在</td><td>题面引用了图片，但图片没有成功落盘</td><td>重新导入原文档；仍失败时把该题图片单独补传</td></tr>
            <tr><td>题干混入分节说明</td><td>把「一、言语理解与表达」等试卷说明切进了题干</td><td>删除题干开头的分节标题后重新导入</td></tr>
            <tr><td>题干重复</td><td>同一份文档里出现相同题干</td><td>确认是否重复粘贴；保留一道即可</td></tr>
          </tbody>
        </table>
        <p class="guide-note">「必修」项会阻止确认入库；「警告」项允许先入库再由内容修复中心处理。建议先把必修项清零再点确认。</p>
      </section>

      <section class="guide-card">
        <h2>六、最常见的新手错误</h2>
        <ol>
          <li>把答案卷当题本上传：预览里每题只剩「第N题」，没有题干。请切换文件或使用「分离导入」。</li>
          <li>题号用「一、二、三」而不是数字：系统按数字题号配对，中文序号会切不出题。</li>
          <li>答案写在解析后面：答案区会为空，解析里混入答案。请固定「答案 → 解析」顺序。</li>
          <li>申论范文放在答案区、解析区留空：请把范文/文章分析放到「文章分析：」之后。</li>
          <li>同一个文件里题目卷和答案卷交替出现：请拆成两份文件，或用合并导入并保证每题答案紧跟该题。</li>
        </ol>
      </section>
    </main>
  </div>
</template>

<script setup lang="ts">
// 纯说明页，无业务请求；保持可被新窗口独立打开，不依赖导入页的临时状态。
</script>

<style scoped>
.guide-page {
  min-height: 100vh;
  background: #f5f7fb;
  color: #1f2937;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', sans-serif;
}

.guide-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  max-width: 1080px;
  margin: 0 auto;
  padding: 32px 24px 20px;
}

.guide-kicker {
  margin: 0 0 6px;
  color: #2563eb;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.guide-head h1 {
  margin: 0;
  font-size: 28px;
  line-height: 1.25;
}

.guide-sub {
  max-width: 720px;
  margin: 10px 0 0;
  color: #5b647a;
  font-size: 14px;
  line-height: 1.7;
}

.guide-back {
  flex: 0 0 auto;
  padding: 8px 14px;
  border: 1px solid #cfd8ea;
  border-radius: 8px;
  background: #fff;
  color: #1d4ed8;
  font-size: 13px;
  text-decoration: none;
}

.guide-back:hover,
.guide-back:focus-visible {
  border-color: #2563eb;
}

.guide-back:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}

.guide-main {
  display: grid;
  gap: 14px;
  max-width: 1080px;
  margin: 0 auto;
  padding: 0 24px 40px;
}

.guide-card {
  padding: 20px 22px;
  border: 1px solid #e5e9f2;
  border-radius: 12px;
  background: #fff;
}

.guide-card h2 {
  margin: 0 0 10px;
  font-size: 18px;
  line-height: 1.35;
}

.guide-card h3 {
  margin: 0 0 8px;
  color: #374151;
  font-size: 14px;
}

.guide-card p,
.guide-card li {
  font-size: 14px;
  line-height: 1.8;
}

.guide-card ul,
.guide-card ol {
  margin: 8px 0 0;
  padding-left: 22px;
}

.guide-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 12px;
}

.guide-sample {
  overflow-x: auto;
  margin: 8px 0 0;
  padding: 12px 14px;
  border: 1px solid #e5e9f2;
  border-radius: 8px;
  background: #f8fafc;
  color: #334155;
  font-size: 12px;
  line-height: 1.8;
  white-space: pre-wrap;
}

.guide-table {
  width: 100%;
  margin-top: 10px;
  border-collapse: collapse;
  font-size: 13px;
}

.guide-table th,
.guide-table td {
  padding: 9px 10px;
  border-bottom: 1px solid #edf0f6;
  text-align: left;
  vertical-align: top;
  line-height: 1.65;
}

.guide-table th {
  background: #f8fafc;
  color: #475569;
  font-weight: 600;
}

.guide-note {
  margin: 12px 0 0;
  padding: 10px 12px;
  border-left: 3px solid #e8a33d;
  background: #fffaf0;
  color: #7c4a03;
}

@media (max-width: 760px) {
  .guide-head {
    flex-direction: column;
    padding-top: 22px;
  }

  .guide-grid {
    grid-template-columns: 1fr;
  }

  .guide-main {
    padding: 0 14px 28px;
  }
}
</style>
