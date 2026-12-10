"""Экран «Обновления приложения» (ТЗ 2.5 / Приложение C).

Центр обновлений:
- «Проверить обновление» — получает manifest.json из публичного GitHub-репозитория
  владельца установки, сравнивает версию (anti-rollback + min_app) и показывает статус.
  При недоступности источника — «не удалось проверить» (не «обновлений нет»).
- «Установить обновление» — скачивает .brupdate, проверяет подпись доверенным ключом,
  SHA-256, anti-rollback, безопасность путей; staging-распаковка → резервная копия →
  копирование файлов. Никаких скриптов из пакета не выполняется. Требует перезапуска.
- Ручной импорт .brupdate — fallback без сети.

Реальный endpoint (репозиторий) выбирает и контролирует владелец; по умолчанию
показан плейсхолдер, который нужно заменить на свой.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

from .. import config
from .. import update as upd_mod
from .. import github_update as gh
from ..ui import components as C


class UpdatesView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        self._last_manifest = None
        self._last_compare = None
        C.demo_banner(self, "Обновления через GitHub: проверка подписи/хешей/anti-rollback, "
                            "staging-распаковка и бэкап. Никаких скриптов из пакета не выполняется.")
        ttk.Label(self, text="Обновления приложения",
                  font=("DejaVu Sans", 12, "bold")).pack(anchor="w", padx=8, pady=(4, 2))

        info = ttk.Frame(self)
        info.pack(fill="x", padx=8, pady=2)
        ttk.Label(info, text=f"Текущая версия: {config.APP_VERSION} (code {config.APP_VERSION_CODE})").pack(side="left", padx=4)
        ttk.Label(info, text=f"Сборка: {config.BUILD_DATE}").pack(side="left", padx=12)

        # репозиторий
        repo_f = ttk.Frame(self)
        repo_f.pack(fill="x", padx=8, pady=2)
        ttk.Label(repo_f, text="GitHub-репозиторий (owner/name):").pack(side="left")
        self.repo_var = tk.StringVar(value=gh.repo_slug())
        ttk.Entry(repo_f, textvariable=self.repo_var, width=40).pack(side="left", padx=4)
        ttk.Button(repo_f, text="Сохранить", command=self._save_repo).pack(side="left", padx=4)

        btns = ttk.Frame(self)
        btns.pack(anchor="w", padx=8, pady=4)
        ttk.Button(btns, text="Проверить обновление", command=self._check).pack(side="left", padx=4)
        ttk.Button(btns, text="Установить обновление", command=self._install).pack(side="left", padx=4)
        ttk.Button(btns, text="Импорт .brupdate вручную…", command=self._import).pack(side="left", padx=4)

        ttk.Label(self, text="Отчёт проверки / установки:",
                  font=("DejaVu Sans", 10, "bold")).pack(anchor="w", padx=8, pady=(4, 0))
        self.report = C.text_dark(self, height=16)
        self.report.pack(fill="both", expand=True, padx=8, pady=4)

    def _save_repo(self):
        gh.set_repo_slug(self.repo_var.get().strip())
        self._set_report(f"Репозиторий сохранён: {gh.repo_slug()}")

    def _check(self):
        self._set_report("Проверка обновления из GitHub…")
        res = gh.fetch_manifest()
        if not res["ok"]:
            self._set_report(
                "НЕ УДАЛОСЬ ПРОВЕРИТЬ обновление.\n\n"
                f"Причина: {res.get('reason', 'неизвестно')}\n\n"
                "Согласно ТЗ 2.5, при недоступности источника показываем 'не удалось проверить', "
                "а не 'обновлений нет'. Убедитесь, что:\n"
                "  • репозиторий указан верно (owner/name);\n"
                "  • в репо есть файл releases/manifest.json (публичный доступ);\n"
                "  • нет блокировки сети до raw.githubusercontent.com.")
            return
        m = res["manifest"]
        self._last_manifest = m
        cmp = gh.compare_version(m)
        self._last_compare = cmp
        lines = [f"Источник: {res['url']}", f"Релиз: {m.get('version')} (code {m.get('version_code')})",
                 f"anti-rollback: текущая {config.APP_VERSION_CODE} → релиз {m.get('version_code')}", ""]
        if cmp.get("update_available"):
            lines.append("✅ ДОСТУПНО ОБНОВЛЕНИЕ")
            lines.append(f"Заметки релиза:\n{m.get('notes', '')}")
            lines.append("\nФайлы в пакете:")
            for f in m.get("files", []):
                lines.append(f"  - {f['path']}  ({f['size']} байт)")
        else:
            lines.append("Обновлений нет (релиз не новее текущей или несовместим).")
            if cmp.get("reason"):
                lines.append(f"Причина: {cmp['reason']}")
        self._set_report("\n".join(lines))

    def _install(self):
        if not self._last_compare or not self._last_compare.get("update_available"):
            messagebox.showwarning("Нечего устанавливать",
                "Сначала нажмите «Проверить обновление» и дождитесь 'ДОСТУПНО ОБНОВЛЕНИЕ'.")
            return
        if self.ctx.live_account_open:
            if not messagebox.askyesno("Внимание", "Открыт реальный счёт. Торговое ядро/стратегии не "
                                                 "следует менять при открытой экспозиции. Продолжить установку?"):
                return
        m = self._last_manifest
        url = m.get("package_url") or gh.package_raw_url()
        dest = config.DATA_DIR / "downloads" / "update.brupdate"
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._set_report(f"Загрузка пакета…\n{url}")
            n = gh.download_package(url, dest)
            self._append(f"Загружено: {n} байт\n")
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            return
        rep = upd_mod.verify_package(dest, config.UPDATE_TRUSTED_PUBLIC_KEY_PEM, config.APP_VERSION_CODE)
        if not rep.ok:
            messagebox.showerror("Пакет отклонён", rep.status)
            self._append(f"Проверка НЕ пройдена: {rep.status}\n")
            self.ctx.storage.add_update_audit("apply", m.get("version"), m.get("version_code"), "fail")
            return
        try:
            upd_mod.stage_extract(dest, config.STAGING_DIR, rep)
            res = upd_mod.apply_staged_to_install(config.STAGING_DIR, config.BASE_DIR, rep, config.BACKUP_DIR)
        except Exception as e:
            messagebox.showerror("Ошибка применения", str(e))
            self.ctx.storage.add_update_audit("apply", m.get("version"), m.get("version_code"), "fail")
            return
        self.ctx.storage.add_update_audit("apply", m.get("version"), m.get("version_code"), "ok")
        self._append(f"Проверка пройдена ✅\nСкопировано файлов: {len(res['copied'])}\n"
                     f"Резервная копия: {res['backup']}\n")
        if res["errors"]:
            self._append("Ошибки: " + "; ".join(res["errors"]) + "\n")
        messagebox.showinfo("Установлено",
            f"Обновление {m.get('version')} применено.\n"
            f"Скопировано файлов: {len(res['copied'])}.\n"
            f"Резервная копия: {res['backup']}\n\nПерезапустите приложение, чтобы изменения вступили в силу.")

    def _import(self):
        path = filedialog.askopenfilename(title="Выберите .brupdate",
                                          filetypes=[(".brupdate", "*.brupdate"), ("ZIP", "*.zip")])
        if not path:
            return
        rep = upd_mod.verify_package(Path(path), config.UPDATE_TRUSTED_PUBLIC_KEY_PEM, config.APP_VERSION_CODE)
        if not rep.ok:
            messagebox.showerror("Пакет отклонён", rep.status)
            return
        try:
            upd_mod.stage_extract(Path(path), config.STAGING_DIR, rep)
            res = upd_mod.apply_staged_to_install(config.STAGING_DIR, config.BASE_DIR, rep, config.BACKUP_DIR)
        except Exception as e:
            messagebox.showerror("Ошибка применения", str(e))
            return
        self.ctx.storage.add_update_audit("apply", rep.manifest.get("version"),
                                          rep.manifest.get("version_code"), "ok")
        messagebox.showinfo("Установлено",
            f"Скопировано файлов: {len(res['copied'])}. Резервная копия: {res['backup']}. "
            "Перезапустите приложение.")

    def _set_report(self, text: str):
        self.report.configure(state="normal")
        self.report.delete("1.0", "end")
        self.report.insert("1.0", text)
        self.report.configure(state="disabled")

    def _append(self, text: str):
        self.report.configure(state="normal")
        self.report.insert("end", text)
        self.report.configure(state="disabled")

    def refresh(self):
        pass
