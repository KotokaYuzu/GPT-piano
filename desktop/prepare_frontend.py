"""Prepare the approved HTML preview for the Windows desktop host."""
import shutil
import sys
from pathlib import Path

preview, destination = map(Path, sys.argv[1:3])
destination.mkdir(parents=True, exist_ok=True)
html = (preview / 'index.html').read_text(encoding='utf-8')


def edit(old, new):
    global html
    if html.count(old) != 1:
        raise ValueError(f'Preview changed; cannot apply desktop integration to {old!r}')
    html = html.replace(old, new, 1)


edit('<title>演奏台 · 界面预览</title>', '<title>✨ 钢琴演奏</title>')
edit('自动换谱板', '自动延音踏板')
edit('          <div class="row"><label>预览音色（自动演奏发声）</label><div class="sw" id="swSound"></div></div>',
     '          <div class="row" hidden style="display:none"><label>浏览器试音</label><div class="sw" id="swSound"></div></div>')
edit('界面预览 · 后端未实现。演奏由计时器模拟。<br>\n            声音默认关闭；需要试听时到「演奏」里打开。<br>\n            曲目为占位数据，取自原程序曲库曲名。',
     '已内置 SalC5Light 原声钢琴音源，免装外部软件即可手弹或自动演奏。<br>\n            支持多种手弹键位切换、空格键延音换气、独立曲谱窗与桌面透明悬浮钢琴；也可切回外部 FreePiano。')
edit('</style>', '''.sw[aria-disabled="true"]{opacity:.45;cursor:default}
body.initializing :is(.panes,#start,#test,#stop,#track){pointer-events:none}
</style>''')
edit('buildPlan(true); renderSongs(); renderSong(); applyLook();', 'document.body.classList.add("initializing"); applyLook();')
edit('$("status").textContent = "选好曲目后点击开始。鼠标点琴键或键帽可以试音。";', '$("status").textContent = "正在加载曲库…";')
edit('function renderSongs(){', '''function escapeHtml(value){
  return String(value).replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
}
function renderSongs(){''')
edit('data-id="\u0024{s.id}"', 'data-id="\u0024{escapeHtml(s.id)}"')
edit('data-fav="\u0024{s.id}"', 'data-fav="\u0024{escapeHtml(s.id)}"')
edit('data-gear="\u0024{s.id}"', 'data-gear="\u0024{escapeHtml(s.id)}"')
edit('<strong>\u0024{s.title}</strong><em>\u0024{s.sub}</em>', '<strong>\u0024{escapeHtml(s.title)}</strong><em>\u0024{escapeHtml(s.sub)}</em>')
edit('</body>', '<script src="desktop-bridge.js"></script>\n</body>')
(destination / 'index.html').write_text(html, encoding='utf-8')
shutil.copy2(Path(__file__).with_name('bridge.js'), destination / 'desktop-bridge.js')
shutil.copy2(Path(__file__).with_name('sheet.html'), destination / 'sheet.html')
for name in ('preview-scores.js', 'keyboard-87.js'):
    shutil.copy2(preview / name, destination / name)
if (preview / 'assets').is_dir():
    shutil.copytree(preview / 'assets', destination / 'assets', dirs_exist_ok=True)
