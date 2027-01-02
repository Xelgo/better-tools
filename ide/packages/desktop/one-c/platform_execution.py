"""Command and debug transports for one selected 1C connection."""

from language import tr
from pathlib import Path

import client_auth
import reader_processes
from ibcmd_auth import check_windows_login
from incremental import PartialPlan, zip_steps
from platform_paths import program
from platform_session import active_session
from process_log import PlatformFailure
from storage import temporary_directory


class Execution:
    session = None
    ibcmd = False
    ibsrv = False

    def inspection_base(self, base, debug):
        return base

    def debug_target(self, folder, kind, common, address, alias):
        # 普通文件和服务器客户端直接连接，调试地址由配置或本地 dbgs 提供。
        return address, alias, None

    def upload(self, root, name, label, plan, files, path, activity, index):
        steps = []
        for number, part in enumerate(plan.loads() if isinstance(plan, PartialPlan) else [plan]):
            # Every load has a package of its own, the base is updated once after the last of them.
            steps[-1:] = zip_steps(root, name, label, part, files, self.ibcmd,
                                   path.with_stem(f"{path.stem}-{number}") if number else path, activity,
                                   agent=self.session is not None)
        return steps, None


def validation_output(log, result):
    from standalone import command_output

    try:
        raw = log.read_bytes()
    except FileNotFoundError:
        raw = b""
    except OSError as exc:
        return str(exc)
    try:
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeError:
        text = raw.decode("cp1251", "replace")
    # GTK prints warnings to stderr even after a successful run. The console matters only without a log.
    return text.strip() or command_output(result).strip()


class DesignerBatch(Execution):
    def run(self, folder, base, common, title, flags, activity, event):
        output = self.execute(folder, base, common, title, flags, on_return=activity.returned)
        return [title + (" — " + output[-2500:] if output else "")]

    def execute(self, folder, base, common, title, flags, *, on_return=None, timeout=None, require_log=False):
        """Keep the full sanitized log until the caller has counted diagnostics."""
        with temporary_directory(prefix="zcode-1c-", ignore_cleanup_errors=require_log) as tmp:
            log = Path(tmp) / "designer.log"
            args = [folder / program("1cv8"), "DESIGNER", *common, "/DisableStartupDialogs",
                    "/DisableStartupMessages", *flags, "/Out", log]
            options = {"timeout": timeout} if timeout is not None else {}
            if require_log:
                options["tree_output"] = Path(tmp)
            result = reader_processes.run_batch(args, client_base=base, **options)
            if on_return:
                on_return(result.returncode)
            if require_log:
                output = validation_output(log, result)
            else:
                output = log.read_text("utf-8-sig", errors="replace").strip() if log.is_file() else ""
            output = client_auth.redact(base, output)
            if require_log and not log.is_file() and not result.returncode:
                raise PlatformFailure(tr("Конфигуратор не создал журнал проверки модулей."), output, reason="missingLog")
            if result.returncode:
                check_windows_login(args, output)
                raise PlatformFailure(tr("{title} · код {returncode}. {value}", {'title': format(title), 'returncode': format(result.returncode), 'value': output[-2500:]}), output)
            return output


class IbcmdBatch(Execution):
    ibcmd = True

    def inspection_base(self, base, debug):
        # ibcmd 读取代次也要求独占文件库。仅预检改用批处理设计器，实际写入仍由 ibcmd 执行。
        if base["kind"] == "file" and debug and debug.can_terminate():
            return dict(base, useStandalone=False)
        return base

    def run(self, folder, base, common, title, flags, activity, event):
        import fast_ibcmd
        import standalone

        # Import into a new folder also uses this plan outside the import assistant.
        if (len(flags) == 3 and flags[:2] == ["config", "export"] and isinstance(flags[2], Path)
                and fast_ibcmd.export(folder, base, flags[2], activity.returned)):
            return ["ibcmd-rs · " + title]
        warnings = standalone.run(folder, base, *flags, on_return=activity.returned)
        if warnings:
            event("warning", tr("Предупреждения ibcmd"), "\n".join(warnings))
        return ["ibcmd · " + title, *warnings]


class AgentExecution(Execution):
    def __init__(self, session):
        self.session = session

    def upload(self, root, name, label, plan, files, path, activity, index):
        steps, _ = super().upload(root, name, label, plan, files, path, activity, index)
        # 服务端配置器也能在导入时返回索引。仅用于本次写入，下次操作仍须查询服务器代次。
        loads = [flags for _, flags in steps[:-1]]
        if "-partial" in loads[0] and index is not None:
            (loads[0][1] / "ConfigDumpInfo.xml").write_text(index.text, encoding="utf-8-sig")
        result_dir = path.with_suffix(".loaded")
        result_dir.mkdir()
        # The next load continues from the index that the previous one has returned.
        for load, target in zip(loads, [*(load[1] for load in loads[1:]), result_dir]):
            load.extend(["-UpdateConfigDumpInfo", target])
        return steps, result_dir

    def run(self, folder, base, common, title, flags, activity, event):
        # 已选中代理后，即使连接断开也不能用批处理重放同一条写命令。
        try:
            output = self.session.execute(flags)
        except PlatformFailure:
            activity.returned(1)
            raise
        activity.returned(0)
        return [title + (" — " + output[-2500:] if output else "")]


class DesignerAgent(AgentExecution):
    """Designer holds the configuration lock while the client uses its normal address."""


class IbsrvAgent(AgentExecution):
    ibsrv = True

    def debug_target(self, folder, kind, common, address, alias):
        import server_database

        agent = self.session
        if server_database.held(agent.base) and (kind != "thin" or address and address != agent.debug_url
                                                or alias and alias != agent.debug_alias or folder != agent.folder):
            raise server_database.work_error("ibsrv", tr("Выберите тонкий клиент той же версии. Оставьте адрес и псевдоним отладки пустыми."))
        if not agent.alive():
            raise ValueError(tr("Автономный сервер завершил работу"))
        if kind != "thin":
            raise ValueError(tr("Для отладки через автономный сервер выберите тонкий клиент"))
        if folder != agent.folder:
            raise ValueError(tr("Версия клиента должна совпадать с версией автономного сервера"))
        if address and address != agent.debug_url:
            raise ValueError(tr("Для запуска через автономный сервер оставьте адрес отладки пустым"))
        if alias and alias != agent.debug_alias:
            raise ValueError(tr("Псевдоним отладки автономного сервера · {debug_alias}", {'debug_alias': agent.debug_alias}))
        common[:2] = ["/WS", agent.client_url]
        return agent.debug_url, agent.debug_alias, agent


def execution_for(base, session):
    # 以工作区实际持有的会话为准。连接建立失败时才按绑定选择批处理工具。
    if session is not None:
        return IbsrvAgent(session) if session.autonomous else DesignerAgent(session)
    return IbcmdBatch() if base.get("useStandalone") else DesignerBatch()


def current_execution(base):
    return execution_for(base, active_session(base))
