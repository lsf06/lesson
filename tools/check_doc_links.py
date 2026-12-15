"""全仓文档引用体检：找出 markdown 里提到的仓库路径，检查是否真实存在。

用途：防止"README 说证据在 X，但 X 不存在"这类问题（第5/11周就出现过）。
只做只读检查，不修改任何文件。

解析顺序（任一层命中即视为有效，避免把"相对当前文档的引用"误报为缺失）：
  1. 仓库根相对路径
  2. 当前 md 所在目录相对路径
  3. 按照路径尾段在仓库中模糊匹配（末两段相同）
  4. 仅文件名在仓库中存在（记为「弱引用」，不计入缺失，但单独列出以便人工确认）

只有四层全不命中的才算「缺失」。

用法：
  python tools/check_doc_links.py              # 列出缺失项
  python tools/check_doc_links.py --strict     # 连「弱引用」也列出
  python tools/check_doc_links.py --evidence   # 只看 evidence/ 与 week*/ 的实质引用
"""

import io
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 只认这些扩展名，避免把 "9.81"、"os.utime"、"10.1.41.175" 误判成文件路径
GOOD_EXT = ('py', 'json', 'md', 'txt', 'png', 'jpg', 'jpeg', 'wav', 'csv', 'log',
            'mjs', 'ps1', 'html', 'espdl', 'ino', 'c', 'h', 'hpp', 'yml', 'yaml',
            'sh', 'bat', 'toml', 'cfg', 'ini', 'js', 'css', 'diff', 'xml', 'sql')

PATH_RE = re.compile(
    r'`([A-Za-z0-9_\-./]+\.(?:' + '|'.join(GOOD_EXT) + r'))`')
# 目录引用：必须以 week*/ evidence/ tools/ deploy/ 开头，且末段不含点（不是文件名）
DIR_RE = re.compile(
    r'`((?:week[0-9][A-Za-z0-9_]*|evidence|tools|deploy)(?:/[A-Za-z0-9_\-]+)*)/`')

SKIP_DIRS = {'.git', '__pycache__', 'node_modules', 'build', 'managed_components',
             '.workbuddy', '_local_scratch', 'dist', 'venv', '.venv', '.idea'}

# 白名单：确实不是「本仓库内的文件」，但引用是合理的。
# 每条都必须写明原因，不允许为了"跑绿"而空泛豁免。
ALLOW = {
    # ESP-IDF 命令行工具，安在开发者机器上，不进仓库
    'idf.py': 'ESP-IDF 自带命令，非仓库文件',
    'CMakeCache.txt': 'CMake 构建中间产物，被 .gitignore 排除',
    'projB_build.log': '构建日志，被 .gitignore 排除',
    'platformio.ini': '第三方组件 esp32-camera 自带 README 里的示例路径，本仓库用 ESP-IDF 不用 PlatformIO',
    '9.81': '物理常数，非路径',
    # 守护星个人项目（另一个仓库）
    'src/delivery.py': '守护星 Guardian-Star 仓库内文件，不在本仓库',
    'src/voice.py': '守护星 Guardian-Star 仓库内文件，不在本仓库',
    'src/guardian_main.py': '守护星 Guardian-Star 仓库内文件，不在本仓库',
    'voice.py': '守护星 Guardian-Star 仓库内文件，不在本仓库',
    'openapi.json': '文中是列举"平台返回 404 的 URL"，不是引用仓库文件',
    # wei/ 是独立复现包（已在 .gitignore 中声明不属于本项目）
    'fit_curve.png': 'wei/ 复现包内的训练曲线，该包整体未入库',
    'loss_history.csv': 'wei/ 复现包内的训练日志，该包整体未入库',
    'esp_ppq/api/espdl_interface.py': 'ESP-PPQ 第三方包内文件',
    'microcourses/02_quantize_sin_model/quantize_onnx_model.py': '乐鑫官方示例里的路径，不在本仓库',
    'bsp_storage.c': 'ESP-IDF 组件内文件，未随仓库分发',
    # 远端 VPS 部署平台（123.58.43.162）上的路径，不属于本仓库。
    # 2026-12-09 实测确认：该平台 SFTP 根为 /workspace，部署入口是 app/server.py + control/deploy.json，
    # 状态与日志在 /status/。平台原始文件已另存 evidence/week01/vps_platform_original/。
    'app/server.py': '远端 VPS 平台上的程序入口路径（/workspace/app/server.py），非仓库文件；原件已存 evidence/week01/vps_platform_original/server.py',
    'control/deploy.json': '远端 VPS 平台的部署指令路径（/workspace/control/deploy.json），非仓库文件',
    'control/deploy.example.json': '远端 VPS 平台自带的示例文件路径，非仓库文件；原件已存 evidence/week01/vps_platform_original/deploy.example.json',
    'deploy.example.json': '同上，远端平台示例文件的简称',
    'deploy.json': '同上，远端平台部署指令的简称',
    'server.py': '远端 VPS 平台程序入口的简称（与仓库内各周 server.py 不同）',
    'status/status.json': '远端 VPS 平台写入的部署状态文件路径（/status/status.json），非仓库文件',
    'status/runtime.log': '远端 VPS 平台写入的容器运行日志路径（/status/runtime.log），非仓库文件',
    'runtime.log': '同上，远端平台日志的简称',
    'workspace/control/deploy.json': '远端 VPS 平台绝对路径的写法（/workspace/control/deploy.json），非仓库文件',
    # 2026-12-15：以下 3 条是文档里**明确标注「已删除」的废物证**，不是有效引用。
    # 保留原文件名是为了让读者知道"当时确实产出过、后来因不可信被删了"，
    # 直接抹掉名字反而让这段自我纠错失去可核对性。文件本身已不存在，属预期。
    'facts_baseline_20261215095146.json': '已删除的废物证（板子已死、无 device_vision），文档在"已删"表格里点名说明，保留名字便于追溯',
    'facts_baseline_20261215095402.json': '同上，已删除的废物证，文档点名说明其残缺原因',
    'facts_wan_only_20261215060932.json': '已删除的废物证（该轮 page_changed=false，判据不成立），文档点名说明后才删的',
    'evidence/week3/facts_wan_only_20261215060932.json': '同上，带路径前缀的写法指向同一个已删除废物证',
}

# 明显不是仓库内路径的扩展名/片段
SKIP_EXT = {'pyc', 'exe', 'dll', 'whl', 'so', 'dylib', 'zip', '7z', 'rar',
            'mp4', 'mp3', 'pdf', 'docx', 'xlsx', 'pptx', 'xmind'}


def build_index():
    """一次遍历，收集仓库内全部文件与目录。"""
    files, dirs = set(), set()
    for root, dnames, fnames in os.walk(REPO):
        dnames[:] = [d for d in dnames if d not in SKIP_DIRS]
        rel_root = os.path.relpath(root, REPO).replace('\\', '/')
        if rel_root == '.':
            rel_root = ''
        for d in dnames:
            dirs.add((rel_root + '/' + d).lstrip('/'))
        for f in fnames:
            files.add((rel_root + '/' + f).lstrip('/'))
    return files, dirs


def walk_md():
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.lower().endswith('.md'):
                yield os.path.join(root, f)


def main():
    strict = '--strict' in sys.argv
    only_ev = '--evidence' in sys.argv
    files, dirs = build_index()
    by_base = {}
    for p in files:
        by_base.setdefault(p.split('/')[-1], []).append(p)
    by_tail2 = {}
    for p in files:
        parts = p.split('/')
        if len(parts) >= 2:
            by_tail2.setdefault('/'.join(parts[-2:]), []).append(p)

    checked = 0
    missing, weak = [], []
    for md in walk_md():
        rel_md = os.path.relpath(md, REPO).replace('\\', '/')
        text = io.open(md, encoding='utf-8', errors='replace').read()
        cands = set()
        for m in PATH_RE.finditer(text):
            c = m.group(1)
            # 处理 "xxx.json/.log" 这类"同一基名多个扩展名"的写法：
            # 拆成 xxx.json 与 xxx.log 分别校验，否则会被当成一个不存在的路径
            mm = re.match(r'^(.*)(\.[A-Za-z0-9]+)/(\.[A-Za-z0-9]+)$', c)
            if mm:
                cands.add(mm.group(1) + mm.group(2))
                cands.add(mm.group(1) + mm.group(3))
            else:
                cands.add(c)
        for m in DIR_RE.finditer(text):
            cands.add(m.group(1).rstrip('/') + '/')
        for c in sorted(cands):
            c2 = c.replace('\\', '/').lstrip('./')
            if any(x in c2 for x in ('*', '...', '<', '>', ' ', 'http', '://')):
                continue
            ext = c2.rsplit('.', 1)[-1].lower() if '.' in c2 else ''
            if ext in SKIP_EXT:
                continue
            if c2 in ALLOW or c2.rstrip('/') in ALLOW:
                continue
            if only_ev and not (c2.startswith('evidence/') or re.match(r'^week[0-9]', c2)):
                continue
            checked += 1
            is_dir = c2.endswith('/')
            target = c2.rstrip('/')

            # 1) 仓库根
            if is_dir:
                if target in dirs:
                    continue
            elif target in files:
                continue
            # 2) 当前文档目录
            docdir = os.path.dirname(rel_md)
            alt = (docdir + '/' + target).lstrip('/') if docdir else target
            if is_dir:
                if alt.rstrip('/') in dirs:
                    continue
            elif alt in files:
                continue
            # 3) 末两段匹配
            if not is_dir and '/'.join(target.split('/')[-2:]) in by_tail2:
                weak.append((rel_md, c2))
                continue
            # 4) 仅文件名匹配
            if not is_dir and target.split('/')[-1] in by_base:
                weak.append((rel_md, c2))
                continue
            missing.append((rel_md, c2, 'dir' if is_dir else 'file'))

    print('=' * 72)
    print('文档引用体检：检查 %d 个路径引用（已豁免 %d 条白名单）'
          % (checked, len(ALLOW)))
    print('=' * 72)

    if missing:
        by_file = {}
        for md, p, kind in missing:
            by_file.setdefault(md, set()).add((p, kind))
        print('\n【缺失】%d 项，分布在 %d 个文档 —— 这些是真正需要修的：\n'
              % (len(missing), len(by_file)))
        for md in sorted(by_file):
            print('  %s' % md)
            for p, kind in sorted(by_file[md]):
                print('      [%s] %s' % ('目录' if kind == 'dir' else '文件', p))
    else:
        print('\n【缺失】无 ✅  —— 所有被引用的路径都能解析到仓库内实体')

    if weak and (strict or not missing):
        print('\n【弱引用】%d 项（仅文件名/末两段能对上，可能是简写，需人工确认）：' % len(weak))
        for md, p in sorted(set(weak))[:80]:
            print('      %-42s <- %s' % (p, md))
        if len(set(weak)) > 80:
            print('      …… 其余 %d 项省略' % (len(set(weak)) - 80))

    return 1 if missing else 0


if __name__ == '__main__':
    sys.exit(main())