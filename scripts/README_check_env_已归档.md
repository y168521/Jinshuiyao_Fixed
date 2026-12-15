# check_env.py 已归档（JS-20261215-20）

2026-12-15 把孤儿检查器名单补上 check_ 前缀后，scripts/check_env.py 被查出全仓无调用者（只在一份演示用的
verify_all_processes.py 清单里被列名字），且它写着旧的 D:\python38 兜底、还会自动 pip install——已不适用。
文件已移到 scripts/archive/check_env.py；环境检测请用 启动金水谣助手.bat/launch_jinshuiyao.py 的 ensure_runtime，
或 python tools/health_watch.py 的每日体检。
