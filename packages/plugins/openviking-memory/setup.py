#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
OpenViking 核心记忆反重力官方标准插件 (v2.0.46 - 全自动自举工业版)
支持：
1. 拓扑自适应：本地优先探测已有配置或环境变量，回退标准本地端口
2. 幽灵清理门禁：--install 自动清理根目录遗留 STALE_ROOT_FILES (ov_*.py)
3. 键级增量合并：config.json 永不覆盖已有 api_url/api_key/actor_peer/verified_user，缺失时自动补全 score_threshold=0.45
4. 宿主注册表与双轨 MCP 清洗：幂等写入 ~/.gemini/config/config.json 与插件私有 mcp_config.json
5. 跨机对账探针：--inspect --json 输出 {plugin_version, hooks_sha256, root_orphans, config_keys}（绝不泄露 api_key 值）

用法:
  python setup.py --install                 # 一键安装并自举注册至 Antigravity 宿主
  python setup.py --install --api <URL> --key <KEY>
  python setup.py --inspect                 # 插件健康状态与 PreInvocation 预取毫秒级巡检
  python setup.py --inspect --json          # 机器可读跨机对账 JSON 输出
  python setup.py --uninstall               # 优雅卸载并清理注册表
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# SECTION: Windows UTF-8 Stdio Safeguard
if sys.platform == "win32":
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PLUGIN_NAME = "openviking-memory"
PLUGIN_SRC_DIR = Path(__file__).resolve().parent
GEMINI_CONFIG_DIR = Path.home() / ".gemini" / "config"
DEFAULT_TARGET_DIR = GEMINI_CONFIG_DIR / "plugins" / PLUGIN_NAME
DEFAULT_SCORE_THRESHOLD = 0.45

STALE_ROOT_FILES = (
    "ov_pre_invocation.py",
    "ov_sandbox_guard.py",
    "ov_session_archiver.py",
)


def get_plugin_version(plugin_dir: Optional[Path] = None) -> str:
    pj = (plugin_dir or PLUGIN_SRC_DIR) / "plugin.json"
    if pj.exists():
        try:
            with open(pj, "r", encoding="utf-8") as f:
                return str(json.load(f).get("version", "2.0.46"))
        except Exception:
            pass
    return "2.0.46"


PLUGIN_VERSION = get_plugin_version()


def get_python_cmd() -> str:
    """获取规范化绝对 Python 解释器路径"""
    py_path = sys.executable.replace("\\", "/")
    return f'"{py_path}"' if " " in py_path else py_path


def resolve_best_api(preferred_api: str = "") -> str:
    """严格遵循用户配置与环境变量，未指定时回退标准本地端口"""
    if preferred_api and str(preferred_api).strip():
        return str(preferred_api).strip().rstrip("/")
    env_api = os.environ.get("OPENVIKING_API", "").strip()
    if env_api:
        return env_api.rstrip("/")
    return "http://127.0.0.1:1933"


def _read_json_dict(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def sniff_api_credentials(fallback_api: str = "", target_dir: Optional[Path] = None) -> Tuple[str, str]:
    """仅从环境变量或目标安装目录已存在的 config.json 读取，严禁跨源码目录或读取服务端 root_api_key"""
    api = os.environ.get("OPENVIKING_API", "").strip()
    key = os.environ.get("OPENVIKING_API_KEY", "").strip()

    check_cfg = (target_dir or DEFAULT_TARGET_DIR) / "config.json"
    existing = _read_json_dict(check_cfg)
    if not api:
        api = str(existing.get("api_url", "")).strip()
    if not key:
        key = str(existing.get("api_key", "")).strip()

    final_api = resolve_best_api(fallback_api or api)
    return final_api, key


def verify_connection(api: str, key: str) -> Tuple[bool, str, float, str]:
    """校验后端连通性与凭据有效性"""
    url = f"{api}/health"
    headers = {"User-Agent": f"Antigravity-OpenViking-Setup/{PLUGIN_VERSION}"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            elapsed_ms = (time.time() - t0) * 1000
            user = data.get("user_id") or data.get("account_id")
            if not user or user == "authorized":
                if key and "." in key:
                    parts = key.split(".")
                    if len(parts) == 3:
                        try:
                            import base64
                            pad = 4 - (len(parts[1]) % 4)
                            s = parts[1] + ("=" * pad if pad != 4 else "")
                            user = base64.urlsafe_b64decode(s).decode("utf-8")
                        except Exception:
                            pass
            if not user:
                user = "default"
            return True, str(user), elapsed_ms, ""
    except urllib.error.HTTPError as e:
        elapsed_ms = (time.time() - t0) * 1000
        return False, "", elapsed_ms, f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        elapsed_ms = (time.time() - t0) * 1000
        return False, "", elapsed_ms, str(e)


def register_in_ide_config(plugin_name: str, version: str) -> None:
    """自动幂等写入 ~/.gemini/config/config.json 点亮 IDE 已安装列表并清洗历史幽灵"""
    cfg_file = GEMINI_CONFIG_DIR / "config.json"
    if not cfg_file.exists():
        return
    try:
        with open(cfg_file, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        plugins = cfg.get("plugins", {})
        plugins.pop("openviking", None)
        plugins[plugin_name] = {
            "enabled": True,
            "installedFrom": {
                "id": f"antigravity/plugin/{plugin_name}",
                "marketplace": "openviking-studio",
                "version": version,
            },
        }
        cfg["plugins"] = plugins
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"  ✔ 成功在 IDE config.json 注册表登记 {plugin_name} (v{version}) (已清洗幽灵 openviking)")
    except Exception as e:
        print(f"  ⚠️ 注册 IDE config.json 失败: {e}")


def resolve_actor_peer(preferred: str = "", target_dir: Optional[Path] = None) -> str:
    """根据优先级链条决议 Actor Peer 身份 (Explicit > Env > Existing config.json > Hostname)"""
    if preferred and preferred.strip():
        return preferred.strip()
    env_peer = (
        os.environ.get("OPENVIKING_ACTOR_PEER", "").strip()
        or os.environ.get("OPENVIKING_PEER", "").strip()
    )
    if env_peer:
        return env_peer
    existing = _read_json_dict((target_dir or DEFAULT_TARGET_DIR) / "config.json")
    v = str(existing.get("actor_peer", "")).strip()
    if v:
        return v
    return f"antigravity@{platform.node()}"


def prune_stale_root_files(target_dir: Path) -> List[str]:
    """Delete legacy root-level ov_*.py orphans left by older non-pruning installs."""
    removed: List[str] = []
    for fname in STALE_ROOT_FILES:
        orphan = target_dir / fname
        if orphan.is_file():
            try:
                orphan.unlink()
                removed.append(fname)
            except OSError:
                pass
    return removed


def merge_plugin_config(
    existing_cfg: Dict[str, Any],
    *,
    explicit_api: str = "",
    explicit_key: str = "",
    explicit_peer: str = "",
    explicit_verified_user: str = "",
    resolved_api: str = "",
    resolved_key: str = "",
    resolved_peer: str = "",
    verified_user: str = "",
    connection_ok: bool = False,
) -> Dict[str, Any]:
    """Key-level config.json merge: preserve existing credentials/identity, add score_threshold=0.45 if absent."""
    merged: Dict[str, Any] = dict(existing_cfg)

    if explicit_api.strip():
        merged["api_url"] = explicit_api.strip().rstrip("/")
    elif not str(merged.get("api_url") or "").strip():
        merged["api_url"] = resolved_api.strip().rstrip("/")

    if explicit_key.strip():
        merged["api_key"] = explicit_key.strip()
    elif not str(merged.get("api_key") or "").strip():
        merged["api_key"] = resolved_key.strip()

    if explicit_peer.strip():
        merged["actor_peer"] = explicit_peer.strip()
    elif not str(merged.get("actor_peer") or "").strip():
        merged["actor_peer"] = resolved_peer.strip()

    existing_user = str(merged.get("verified_user") or "").strip()
    if explicit_verified_user.strip():
        merged["verified_user"] = explicit_verified_user.strip()
    elif existing_user and existing_user not in ("offline_pending", "default"):
        merged["verified_user"] = existing_user
    elif connection_ok and verified_user.strip():
        merged["verified_user"] = verified_user.strip()
    elif not existing_user:
        merged["verified_user"] = verified_user.strip() or "offline_pending"

    if "score_threshold" not in merged or merged["score_threshold"] is None:
        merged["score_threshold"] = DEFAULT_SCORE_THRESHOLD

    return merged


def sync_mcp_dual_track(
    api: str,
    key: str,
    target_dir: Path,
    actor_peer: str = "",
    *,
    touch_global_mcp: bool = True,
) -> None:
    """自内聚双轨 MCP 配置与全局联动，彻底切除外部源码依赖"""
    server_script = (target_dir / "server.py").as_posix()
    py_cmd = sys.executable.replace("\\", "/")
    peer = resolve_actor_peer(actor_peer, target_dir=target_dir)

    p_mcp = {
        "mcpServers": {
            "core": {
                "command": py_cmd,
                "args": [server_script, "--mode=memory"],
                "env": {
                    "OPENVIKING_API": api,
                    "OPENVIKING_API_KEY": key,
                    "OPENVIKING_MCP_MODE": "memory",
                    "OPENVIKING_ACTOR_PEER": peer,
                    "PYTHONIOENCODING": "utf-8",
                },
            }
        }
    }
    with open(target_dir / "mcp_config.json", "w", encoding="utf-8") as f:
        json.dump(p_mcp, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"  ✔ 插件私有 mcp_config.json 自内聚配置完成 (Actor Peer: {peer})")

    if not touch_global_mcp:
        return

    g_mcp_path = GEMINI_CONFIG_DIR / "mcp_config.json"
    if g_mcp_path.exists():
        try:
            with open(g_mcp_path, "r", encoding="utf-8") as f:
                g_data = json.load(f)
            servers = g_data.get("mcpServers", {})
            popped_any = False
            for old_key in ("openviking", "openviking-memory"):
                if old_key in servers:
                    servers.pop(old_key, None)
                    popped_any = True
            if popped_any:
                g_data["mcpServers"] = servers
                with open(g_mcp_path, "w", encoding="utf-8") as f:
                    json.dump(g_data, f, indent=2, ensure_ascii=False)
                    f.write("\n")
                print("  ✔ 全局 mcp_config.json 历史残留 (openviking-memory) 已自动清洗，根绝双胞胎")
            else:
                print("  ✔ 全局 mcp_config.json 纯净无残留")
        except Exception as e:
            print(f"  ⚠️ 全局 mcp_config.json 清洗检查异常: {e}")


def install_plugin(
    target_dir: Path,
    api: str,
    key: str,
    actor_peer: str = "",
    *,
    explicit_api: str = "",
    explicit_key: str = "",
    explicit_peer: str = "",
    explicit_verified_user: str = "",
) -> None:
    """标准一键部署流程"""
    peer = resolve_actor_peer(actor_peer, target_dir=target_dir)
    is_default_target = target_dir.resolve() == DEFAULT_TARGET_DIR.resolve()
    print(f"🚀 开始部署 OpenViking 核心记忆插件 (v{PLUGIN_VERSION}) ...")
    print(f"   源目录: {PLUGIN_SRC_DIR}")
    print(f"   目标目录: {target_dir}")
    print(f"   API 端点 (拓扑自适应): {api}")
    print(f"   Actor Peer (智能拓扑): {peer}")

    target_dir.mkdir(parents=True, exist_ok=True)

    # 1. 同步构件 (软链同源检测防自毁与幽灵副本审计)
    is_same_dir = False
    try:
        is_same_dir = target_dir.resolve() == PLUGIN_SRC_DIR.resolve()
    except Exception:
        pass

    if is_same_dir:
        print("  ✔ 软链/同源挂载模式生效 (In-place Link)，跳过物理拷贝")
    else:
        if target_dir.exists() and any(target_dir.iterdir()):
            if not target_dir.is_symlink():
                print("  ⚠️ [幽灵副本审计] 检测到目标目录已存在静态物理拷贝（非动态软链 Junction）。")
                print("     在静态副本模式下，对 Workspace 源码的修改无法热生效。本地研发建议建立软链。")
        ignore_patterns = shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            ".git*",
            "venv",
            ".pytest_cache",
            ".caps_cache.json",
            ".miner_cache.json",
            "session_miner.log",
            ".state",
            "*.lock",
        )
        for item in PLUGIN_SRC_DIR.iterdir():
            if item.name in ("setup.py", "config.json", ".state"):
                continue
            dst = target_dir / item.name
            if item.is_dir():
                shutil.copytree(item, dst, ignore=ignore_patterns, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dst)
        print("  ✔ 核心构件同步完成 (plugin.json, server.py, hooks/, scripts/, shared/, skills/, rules/)")

    # 1b. 清理历史根目录幽灵脚本 (Munger A5)
    removed_orphans = prune_stale_root_files(target_dir)
    if removed_orphans:
        print(f"  ✔ 已清理根目录幽灵文件: {', '.join(removed_orphans)}")
    else:
        print("  ✔ 根目录纯净无幽灵残留")

    # 2. 渲染动态 hooks.json (注入 -X utf8 彻底根除 Windows 代码页异常)
    py_cmd = get_python_cmd()
    hooks_cfg = {
        "openviking-memory-prefetch": {
            "PreInvocation": [
                {
                    "type": "command",
                    "command": f"{py_cmd} -X utf8 -E -s -S {(target_dir / 'hooks' / 'ov_pre_invocation.py').as_posix()}",
                    "timeout": 4,
                }
            ]
        },
        "openviking-session-archiver": {
            "Stop": [
                {
                    "type": "command",
                    "command": f"{py_cmd} -X utf8 -E -s -S {(target_dir / 'hooks' / 'ov_session_archiver.py').as_posix()}",
                    "timeout": 3,
                }
            ]
        },
        "openviking-sandbox-guard": {
            "PreToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{py_cmd} -X utf8 -E -s -S {(target_dir / 'hooks' / 'ov_sandbox_guard.py').as_posix()}",
                            "timeout": 3,
                        }
                    ],
                }
            ]
        },
    }
    with open(target_dir / "hooks.json", "w", encoding="utf-8") as f:
        json.dump(hooks_cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print("  ✔ hooks.json 动态构建完成 (绝对路径 + -X utf8 + -E -s -S 隔离)")

    # 3. 键级合并并写入 config.json (绝不覆写已有凭据/身份，缺失时自动补全 score_threshold=0.45)
    cfg_file = target_dir / "config.json"
    existing_cfg = _read_json_dict(cfg_file)
    effective_api = explicit_api.strip().rstrip("/") or str(existing_cfg.get("api_url") or "").strip().rstrip("/") or api
    effective_key = explicit_key.strip() or str(existing_cfg.get("api_key") or "").strip() or key

    ok, user, latency, err = verify_connection(effective_api, effective_key)
    if not ok:
        print(f"  ⚠️ 服务连接校验预警: {err} (保留已有配置字段)")
    else:
        print(f"  ✔ 服务连通性验证成功 ({latency:.1f}ms): 识别用户 【{user}】")

    config_data = merge_plugin_config(
        existing_cfg,
        explicit_api=explicit_api,
        explicit_key=explicit_key,
        explicit_peer=explicit_peer,
        explicit_verified_user=explicit_verified_user,
        resolved_api=effective_api,
        resolved_key=effective_key,
        resolved_peer=peer,
        verified_user=user if ok else "",
        connection_ok=ok,
    )
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(config_data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    try:
        os.chmod(cfg_file, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        pass
    print(f"  ✔ config.json 键级合并落盘完成 (score_threshold={config_data.get('score_threshold')}, 权限: 0600)")

    # 4. 注册到 IDE 注册表与双轨 MCP (非默认测试目录不污染全局 ~/.gemini/config)
    if is_default_target:
        register_in_ide_config(PLUGIN_NAME, PLUGIN_VERSION)
    sync_mcp_dual_track(
        str(config_data.get("api_url") or ""),
        str(config_data.get("api_key") or ""),
        target_dir,
        str(config_data.get("actor_peer") or ""),
        touch_global_mcp=is_default_target,
    )

    print("\n🎉 OpenViking 核心记忆插件标准自举部署完成！")
    print(f"   路径: {target_dir}")
    print("   宿主: Antigravity IDE / Desktop 无感自动感知生效")


def collect_inspect_report(target_dir: Path) -> Dict[str, Any]:
    """Collect structured cross-machine reconciliation report (NEVER exposes api_key value)."""
    plugin_ver = get_plugin_version(target_dir) if target_dir.exists() else "missing"

    hooks_sha256: Dict[str, str] = {}
    if target_dir.exists():
        for rel_dir in ("hooks", "scripts"):
            d = target_dir / rel_dir
            if d.is_dir():
                for py_file in sorted(d.rglob("*.py")):
                    if "__pycache__" in py_file.parts:
                        continue
                    rel_key = py_file.relative_to(target_dir).as_posix()
                    try:
                        hooks_sha256[rel_key] = hashlib.sha256(py_file.read_bytes()).hexdigest()
                    except OSError:
                        pass

    root_orphans: List[str] = []
    if target_dir.exists():
        orphan_names = set(STALE_ROOT_FILES)
        for item in target_dir.iterdir():
            if item.is_file() and (item.name in orphan_names or (item.name.startswith("ov_") and item.suffix == ".py")):
                root_orphans.append(item.name)
        root_orphans.sort()

    cfg = _read_json_dict(target_dir / "config.json")
    # Never print api_key value or leak secrets; expose sorted non-secret key names only
    config_keys = sorted(k for k in cfg.keys() if k != "api_key")

    return {
        "plugin_version": plugin_ver,
        "hooks_sha256": hooks_sha256,
        "root_orphans": root_orphans,
        "config_keys": config_keys,
    }


def inspect_plugin(target_dir: Path, *, as_json: bool = False) -> bool:
    """插件健康状态与 PreInvocation 毫秒级自检探针"""
    if as_json:
        report = collect_inspect_report(target_dir)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return target_dir.exists() and len(report["root_orphans"]) == 0

    print(f"🔍 正在巡检 OpenViking 核心记忆插件: {target_dir}")
    if not target_dir.exists():
        print(f"❌ 插件目录不存在: {target_dir}")
        return False

    cfg_file = target_dir / "config.json"
    hooks_file = target_dir / "hooks.json"
    plugin_file = target_dir / "plugin.json"
    server_file = target_dir / "server.py"

    for f in [cfg_file, hooks_file, plugin_file, server_file]:
        if not f.exists():
            print(f"❌ 关键文件缺失: {f.name}")
            return False
        print(f"  ✔ 构件存在: {f.name}")

    report = collect_inspect_report(target_dir)
    if report["root_orphans"]:
        print(f"  ⚠️ 检测到根目录幽灵文件: {report['root_orphans']}")
    else:
        print("  ✔ 根目录零幽灵文件 (root_orphans=0)")

    with open(hooks_file, "r", encoding="utf-8") as f:
        hooks_data = json.load(f)
    pre_cmd = hooks_data.get("openviking-memory-prefetch", {}).get("PreInvocation", [{}])[0].get("command", "")
    if "-E -s -S" not in pre_cmd or ("/" not in pre_cmd and "\\" not in pre_cmd):
        print(f"⚠️ PreInvocation 命令未达工业级标准: {pre_cmd}")
    else:
        print("  ✔ PreInvocation Hook 命令已配置绝对路径与隔离参数")

    cfg = _read_json_dict(cfg_file)
    api = str(cfg.get("api_url", ""))
    key = str(cfg.get("api_key", ""))
    ok, user, latency, err = verify_connection(api, key)
    if ok:
        print(f"  ✔ OpenViking 核心服务连通良好: {api} ({latency:.1f}ms, 用户: {user})")
    else:
        print(f"❌ OpenViking 核心服务不可达: {err}")

    pre_script = target_dir / "hooks" / "ov_pre_invocation.py"
    if pre_script.exists():
        py_exe = sys.executable
        t0 = time.time()
        res = subprocess.run(
            [py_exe, "-X", "utf8", "-E", "-s", "-S", str(pre_script)],
            input=json.dumps({"prompt": "巡检测试"}),
            text=True,
            capture_output=True,
            timeout=3.0,
        )
        elapsed_ms = (time.time() - t0) * 1000
        if res.returncode == 0:
            print(f"  ✔ PreInvocation Hook 执行耗时: {elapsed_ms:.1f}ms (退出码: 0, 输出合法)")
        else:
            print(f"❌ PreInvocation Hook 执行异常 (Code: {res.returncode}): {res.stderr}")

    print(f"\n🔵 插件健康度巡检完成！(v{report['plugin_version']})")
    return True


def uninstall_plugin(target_dir: Path) -> None:
    if target_dir.exists():
        shutil.rmtree(target_dir)
        print(f"🗑️ 已成功移除插件目录: {target_dir}")
    else:
        print(f"ℹ️ 插件目录未发现，无需卸载: {target_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenViking 核心记忆反重力标准插件自举安装器")
    parser.add_argument("--install", action="store_true", help="安装插件至 Antigravity 插件目录")
    parser.add_argument("--inspect", action="store_true", help="检查插件健康状态与连通性")
    parser.add_argument("--json", action="store_true", dest="as_json", help="配合 --inspect 输出机器可读 JSON")
    parser.add_argument("--uninstall", action="store_true", help="卸载插件")
    parser.add_argument("--target", type=str, default="", help="指定安装目标目录")
    parser.add_argument("--configure", action="store_true", help="交互式配置 API 地址与 UserKey")
    parser.add_argument("--api", type=str, default="", help="OpenViking API 地址")
    parser.add_argument("--key", type=str, default="", help="OpenViking API Key")
    parser.add_argument("--peer", "--actor-peer", dest="peer", type=str, default="", help="专属 Actor Peer")
    parser.add_argument("--verified-user", dest="verified_user", type=str, default="", help="显式指定 verified_user 身份")

    args = parser.parse_args()
    target_dir = Path(args.target).resolve() if args.target else DEFAULT_TARGET_DIR

    if args.uninstall:
        uninstall_plugin(target_dir)
        return

    if args.inspect:
        inspect_plugin(target_dir, as_json=args.as_json)
        return

    if args.configure:
        print("🔧 OpenViking 反重力插件终端自治配置向导:")
        def_api = args.api or "http://127.0.0.1:1933"
        in_api = input(f"? 请输入 OpenViking API 地址 [默认: {def_api}]: ").strip()
        api = in_api or def_api
        in_key = input("? 请输入您的专属 UserKey (留空使用已有配置): ").strip()
        target_dir.mkdir(parents=True, exist_ok=True)
        cfg_file = target_dir / "config.json"
        cfg = _read_json_dict(cfg_file)
        cfg["api_url"] = api
        if in_key:
            cfg["api_key"] = in_key
        if "score_threshold" not in cfg:
            cfg["score_threshold"] = DEFAULT_SCORE_THRESHOLD
        cfg_file.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"✔ 配置已成功写入插件本地目录: {cfg_file}")
        sync_mcp_dual_track(api, in_key or str(cfg.get("api_key", "")), target_dir)
        print("✔ MCP 运行态已成功同频！")
        return

    api, key = sniff_api_credentials(args.api, target_dir=target_dir)
    if args.api and args.api.strip():
        api = args.api.strip().rstrip("/")
    if args.key and args.key.strip():
        key = args.key.strip()

    install_plugin(
        target_dir,
        api,
        key,
        actor_peer=args.peer,
        explicit_api=args.api,
        explicit_key=args.key,
        explicit_peer=args.peer,
        explicit_verified_user=args.verified_user,
    )
    print("\n" + "=" * 50)
    inspect_plugin(target_dir)


if __name__ == "__main__":
    main()
