# Jinshuiyao auto-sync (called by Windows Task Scheduler via 同步代码.bat, every 2 hours)
# 完整链路: pull -> 白名单提交源码/文档 -> push -> 双副本活文档回拷 -> vault刷新 -> 蒸馏 -> 数据守卫 -> 知识索引保鲜
# 2026-08-12 修复: 计划任务实际只跑同步代码.bat(裸 pull+add -A)，本文件被绕过约10天；bat 已改为委托本 ps1。
# Commits only source/docs, ignores runtime data. Exits silently when no changes.
$ErrorActionPreference = "SilentlyContinue"
$Repo = "C:\Users\Administrator\Nutstore\1\我的坚果云\模型\Jinshuiyao_Fixed"
$Log = Join-Path $Repo "金水谣数据\log\auto_sync.log"
$env:GIT_SSH_COMMAND = "ssh -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=15"
$env:PYTHONIOENCODING = "utf-8"
$env:GIT_OPTIONAL_LOCKS = "0"
# 中文提交信息/日志不乱码（JS-20261213-10）：
#   git 的 stdout 是 UTF-8，PowerShell 5.1 默认按控制台代码页(GBK)解码原生命令输出，
#   于是中文提交信息被解成乱码写进 auto_sync.log（实况：08:00 那行 pushed 全乱码）。
#   [Console]::OutputEncoding 管的正是"怎么解码子进程输出"，不是只管自己怎么打印。
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:GIT_PAGER = "cat"

function Notify($msg) {
    Add-Type -AssemblyName System.Windows.Forms -ErrorAction SilentlyContinue
    [System.Windows.Forms.MessageBox]::Show($msg, "金水谣自动同步", "OK", "Warning") | Out-Null
}

# JS-20261130-15：网络抖动类「可自愈」提醒不再每轮弹窗。
# 零 stash 设计已保证改动留在本地、下轮自动补推，用户无需做任何操作；
# 每半小时弹一次只会制造焦虑（用户："一下子就跳一下子就跳太快了也太烦人了"）。
# 连续失败 >=3 轮才提醒一次，之后每 3 轮提醒一次，既刷不了屏，真断网也漏不掉。
$PushFailStreakFile = Join-Path $Repo "金水谣数据\log\push_fail_streak.txt"
function Note-PushFail {
    $n = 0
    if (Test-Path -LiteralPath $PushFailStreakFile) {
        $raw = (Get-Content -LiteralPath $PushFailStreakFile -Raw -ErrorAction SilentlyContinue).Trim()
        if ($raw -match '^\d+$') { $n = [int]$raw }
    }
    $n = $n + 1
    $n | Out-File -LiteralPath $PushFailStreakFile -Encoding utf8 -NoNewline
    if ($n -ge 3 -and ($n % 3) -eq 0) {
        Notify "已连续 $n 轮没推成功（多半是网络断了）。改动全部保存在本机，网络恢复后会自动补推，不需要你操作。"
    }
}
function Clear-PushFail {
    "0" | Out-File -LiteralPath $PushFailStreakFile -Encoding utf8 -NoNewline
}

Set-Location -LiteralPath $Repo
function Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Out-File -FilePath $Log -Append -Encoding utf8 }

# 0) 定位 git（2026-09-19 修复 JS-20260919-07）：
#    计划任务环境下 PortableGit 不在 PATH 上，裸 `git` 会静默失败 → pull 恒报 offline。
#    改为候选路径探测，并把 git 所在目录临时加入 PATH（供 git 内部调用 ssh 等组件）。
function Resolve-Git {
    $cands = @()
    # JS-20261015-02 修复：原通配路径只回退一级，实际解析成 AppData\.workbuddy
    # （不存在）⇒ 0 命中；计划任务环境 PATH 里又没有 git ⇒ Get-Command 兜底也失败
    # ⇒ 自动同步每轮 FATAL「找不到 git.exe」。现把项目约定真源放在最前：
    $cands += "E:\下载\Git\cmd\git.exe"
    $cands += "E:\下载\Git\bin\git.exe"
    $cands += (Get-ChildItem "$env:LOCALAPPDATA\..\..\.workbuddy\binaries\PortableGit\versions\*\cmd\git.exe" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    $cands += "C:\Users\Administrator\.workbuddy\binaries\PortableGit\versions\1.2.0\cmd\git.exe"
    $cands += "C:\Program Files\Git\cmd\git.exe"
    $cands += "C:\Program Files (x86)\Git\cmd\git.exe"
    foreach ($c in $cands) { if ($c -and (Test-Path -LiteralPath $c)) { return $c } }
    $w = Get-Command git -ErrorAction SilentlyContinue
    if ($w) { return $w.Source }
    return $null
}
$git = Resolve-Git
if (-not $git) {
    Log "FATAL: 找不到 git.exe，同步中止"
    exit 1
}
$env:PATH = (Split-Path -Parent $git) + ";" + $env:PATH
function git { & $script:git @args }

# 0.5) 定位 python（2026-09-24 JS-20260924-09：提前到 step1 前，供留痕预检使用）
function Resolve-Py {
    $cands = @(
        "$env:LOCALAPPDATA\Jinshuiyao\venv\Scripts\python.exe",
        "E:\Project_Env\jinshuiyao_env\Scripts\python.exe",
        "D:\Project_Env\jinshuiyao_env\Scripts\python.exe",
        "C:\Project_Env\jinshuiyao_env\Scripts\python.exe",
        "E:\Python314\python.exe",
        "C:\Python314\python.exe"
    )
    foreach ($c in $cands) { if (Test-Path -LiteralPath $c) { return $c } }
    return $null
}

# 1.5) 补推「已手动 commit 但没 push」的提交（2026-09-20 修复 JS-20260920-06）
#    原逻辑只在"有未暂存改动"时才 commit+push；AI 在会话里手动 commit 后工作区干净，
#    分支走到 "nothing staged, skip commit" → 本地提交永远推不上去（曾滞留 4 个提交）。
#    违反「git 别长期领先远端」铁律，故无改动时也要检查未推送提交并补推。
function Push-Pending {
    $pending = git -c core.quotepath=false log --oneline origin/master..HEAD 2>$null | Where-Object { $_ }
    if (($pending | Measure-Object).Count -gt 0) {
        $n = ($pending | Measure-Object).Count
        git push origin master 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Clear-PushFail
            Log "pushed $n pending commit(s): $(($pending | Select-Object -First 3) -join '; ')"
        } else {
            Log "push pending FAILED (network?), $n commit(s) still local"
            Note-PushFail   # JS-20261130-15：可自愈，不弹窗；连续失败才提醒
        }
    }
}

# 5)~8) 维护链（vault / 蒸馏 / 数据真相 / 知识索引）
#   JS-20261214-03：旧实现把 5~8 步放在「缺留痕 → exit 0」之后，于是 AI 干活期间
#   几乎每轮都在第 4 步退出，整条维护链被"提交门禁"连坐——实测蒸馏、vault、
#   数据真相三条日志同时停在 2026-12-13 11:23，近 22 小时一次没跑。
#   这些步骤以只读为主，与"本次能不能提交"无关，故抽成函数，两条路径都调用。
function Invoke-Maintenance {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Administrator\Nutstore\1\我的坚果云\模型\obsidian-vault\刷新vault.ps1" 2>&1 | Out-Null
    $py = Resolve-Py
    if ($py) {
        Log "step6/7/8 python = $py"
        & $py "$Repo\tools\auto_distill.py" 2>&1 | Out-Null
    } else {
        Log "step6/7/8 SKIPPED: 找不到可用的 python.exe（候选路径全部不存在）"
    }
    if (Test-Path $py) {
        $truthOut = & $py "$Repo\tools\auto_data_truth.py" 2>&1
        $truthCode = $LASTEXITCODE
        $truthHint = ($truthOut | Where-Object { $_ -match "建议:" } | Select-Object -First 1)
        if ($truthCode -eq 0) {
            Log "data truth: healthy"
        } elseif ($truthCode -eq 2) {
            Log "data truth: critical (exit=$truthCode) $truthHint"
        } else {
            # 把"为什么降级"一起写进日志：只写 degraded (exit=1) 等于让人每天翻一次明细
            Log "data truth: degraded (exit=$truthCode) $truthHint"
        }
        if ($truthOut -match "STATUS-CHANGED") {
            Notify "数据真实性检测状态变化: $(($truthOut | Select-Object -Last 1))"
        }
    }
    if (Test-Path $py) {
        & $py "$Repo\tools\gen_knowledge_index.py" 2>&1 | Out-Null
    }
}

# 1) Fetch remote first (laptop may have pushed).
#    JS-20261128-12 根治「stash 吞改动」：旧逻辑 git stash push -u 把所有未提交改动
#    （含新建文件）藏起来 → pull --rebase → stash pop；pop 一旦冲突，脚本直接
#    git stash drop 把改动扔掉，工作区回到 HEAD 旧版——2026-11-28 实证吞掉 21 天
#    未提交改动（用户反复看到"改了没变化"），靠检查点 refs/checkpoints/* 才救回。
#    新原则（开源 git-rebase-sync.sh 同款思路）：改动先落地成 commit，再同步，全程零手写 stash。
#    fetch 只更新 origin/master 指针，不碰工作区，任何情况下都安全；
#    pull --rebase 延后到 4.5 步（本地 commit 之后再同步）。
git -c core.quotepath=false fetch origin master 2>&1 | Out-Null
Log "fetch done; pull --rebase deferred to after local commit (zero-stash policy)"

# 2) Collect changed source/doc paths (exclude runtime data)
$rows = git -c core.quotepath=false status --porcelain 2>$null | Where-Object { $_ -and $_.Length -gt 3 }
$noise = @(
    "correlation_matrix.json", "predictions.json",
    "auto_audit_report.json", "brain_state.json",
    "auto_sync.log", "token_usage.json",
    "server\config.py",
    "__pycache__", ".ruff_cache", ".pytest_cache"
)
$candidates = @()
foreach ($r in $rows) {
    $p = $r.Substring(3).Trim('"').Replace("/", "\")
    $skip = $false
    foreach ($n in $noise) { if ($p -like "*$n*") { $skip = $true; break } }
    if (-not $skip) {
        $ext = [IO.Path]::GetExtension($p).ToLower()
        if ($ext -in @(".py", ".md", ".bat", ".html", ".css", ".js", ".json", ".sh")) {
            $candidates += $p
        }
    }
}
if ($candidates.Count -gt 0) {
    # 3) Stage candidates
    foreach ($c in $candidates) {
        git add -- "$c" 2>&1 | Out-Null
    }

    # 4) Commit + push only when something staged (带门禁, 不再 --no-verify:
    #    防止坏代码/未验证改动绕过 pre-commit 直接入库, W63补32 修复)
    $staged = git diff --cached --name-only 2>$null | Where-Object { $_ }
    if ($staged.Count -gt 0) {
        # 4.0) 留痕预检（JS-20260924-09）：有源码改动但缺当日留痕时，跳过本次提交，
        #      等 AI 补留痕后下一个周期再提交。不 exit 1，避免自动同步被卡死。
        $_py = Resolve-Py
        if ($_py) {
            $trailRc = & $_py "$Repo/tools/check_trail_compliance.py" 2>&1 | Out-String
        } else {
            $trailRc = "WARN: 找不到 python，跳过留痕预检"
            $LASTEXITCODE = 0
        }
        if ($LASTEXITCODE -ne 0) {
            git reset --mixed 2>&1 | Out-Null
            Log "skip commit: 缺留痕（交接中心/总索引/经验箱未登记当日改动），等下周期"
            Log $trailRc
            # 【JS-20261020-02 · P0-1】静默跳过是本方案要根治的头号问题：
            #   缺留痕 -> exit 0 -> 三件套永不更新 -> 收工门禁永远 FAIL -> 永远跳过，
            #   而计划任务 LastTaskResult=0 完全看不出异常（本轮已实证踩过）。
            #   守卫式跳过必须"留痕 + 告警"，不能无声退出。
            if ($_py) {
                & $_py "$Repo/utils/alert_hub.py" CRITICAL "自动同步" "缺留痕已跳过本次提交（改动滞留、未推送）" "补交接中心/总索引/经验箱当日登记" 2>&1 | Out-Null
            }
            # JS-20261128-12：缺留痕跳过 commit 前，也要补推已有本地提交——
            # 不能因为留痕没补，连已落库的提交都滞留不推送。
            Push-Pending
            # JS-20261214-03：维护链不再被留痕门禁连坐，跳过提交也要跑。
            Invoke-Maintenance
            exit 0
        }
        $commitOut = git commit -m "auto-sync: automatic sync $(Get-Date -Format 'yyyy-MM-dd HH:mm')" 2>&1 | Out-String
        $commitOk = $LASTEXITCODE -eq 0
        if (-not $commitOk) {
            $commitOut | Out-File -FilePath $Log -Append -Encoding utf8
            git reset --mixed 2>&1 | Out-Null
            Log "commit blocked by pre-commit gate, staged files reset (see above)"
            exit 1
        }
        git push origin master 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Clear-PushFail
            Log "committed and pushed ($($staged.Count) files)"
            # 4.1) 提交后把关键活文档拷回根目录并校准 mtime
            #     （GITSYNC 双向检查要求 repo 不领先根目录，JS-20260804-XX 校准）
            $keyFiles = @(
                "启动提示词.txt", "复制启动提示词.bat",
                "金水谣_纲.md", "金水谣_契.md", "金水谣_录.md",
                "AI协作交接中心.md", "工作留痕总索引.md",
                "金水谣助手门户.html",
                "金水谣数据\log\经验收集箱.md",
                # JS-20261130-15：决策卡根目录镜像曾落后仓库真源 111 行，
                # 两份对不上＝多版本知识库，正是「记了还重复踩」的隐蔽原因；
                # 一并纳入活文档回拷，以后自动保持一致。
                "金水谣数据\log\ai_decisions.md"
            )
            $RootDir = Split-Path -Parent $Repo
            foreach ($kf in $keyFiles) {
                $repoPath = Join-Path $Repo $kf
                $rootPath = Join-Path $RootDir $kf
                if ((Test-Path -LiteralPath $repoPath) -and (Test-Path -LiteralPath $rootPath)) {
                    Copy-Item -LiteralPath $repoPath -Destination $rootPath -Force
                    $src = Get-Item -LiteralPath $repoPath
                    $dst = Get-Item -LiteralPath $rootPath
                    $dst.LastWriteTime = $src.LastWriteTime
                }
            }
            Log "key docs mirrored back to root dir"
        } else {
            Log "commit ok but push failed (network?)"
            Note-PushFail   # JS-20261130-15：可自愈，不弹窗；连续失败才提醒
        }
    } else {
        Log "nothing staged, skip commit"
        Push-Pending
    }
} else {
    Log "no source changes, skip"
    Push-Pending
}

# 4.5) 同步远端（JS-20261128-12：零手写 stash 收尾）——走到这里时：
#      · 源码改动要么已 commit（工作区只剩运行时噪音文件）；
#      · 要么因缺留痕被原样保留（上一分支已 exit，绝不动工作区）。
#      远端有新提交时才 pull --rebase；autoStash 让 git 自己处理"噪音文件挡 rebase"，
#      冲突时 autostash 的 stash 由 git 保留在栈里（脚本绝不 drop），rebase --abort 兜底。
$behind = git rev-list --count HEAD..origin/master 2>$null
if ($behind -and ([int]($behind | Select-Object -First 1)) -gt 0) {
    git -c rebase.autoStash=true -c core.quotepath=false pull --rebase origin master 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        git rebase --abort 2>&1 | Out-Null
        Log "pull --rebase failed/conflict: aborted, local state untouched, retry next cycle"
        Notify "同步远端时遇到冲突，已恢复原状，本地改动完好，下个周期自动重试。"
    } else {
        Log ("pull --rebase ok, behind=" + ($behind | Select-Object -First 1))
        Push-Pending
    }
}

# 5)~8) 维护链：vault / 蒸馏 / 数据真相 / 知识索引（JS-20261214-03 抽成函数，
#     缺留痕跳过的分支也会调用，避免维护链被提交门禁连坐）
Invoke-Maintenance

exit 0
