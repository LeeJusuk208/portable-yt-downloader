from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class LanguageEntry:
    code: str
    name: str
    native_name: str
    locale_file: str
    enabled: bool = True


class LocaleManager:
    def __init__(
        self,
        base_dir: Path,
        languages_path: Path | None = None,
        display_enable_path: Path | None = None,
        language_code: str | None = None,
    ) -> None:
        self.base_dir = base_dir
        self.languages_path = languages_path or (base_dir / "languages.json")
        self.display_enable_path = display_enable_path or (base_dir / "display_enable.json")

        self.available_languages: list[LanguageEntry] = []
        self.default_language_code: str = "ko"
        self.current_language_code: str = "ko"
        self.messages: dict[str, Any] = {}
        self.display_enable: dict[str, Any] = {}

        self.reload(language_code=language_code)

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        try:
            with path.open("r", encoding="utf-8") as fp:
                data = json.load(fp)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def reload(self, language_code: str | None = None) -> None:
        lang_cfg = self._read_json(self.languages_path)
        raw_langs = lang_cfg.get("languages")
        entries: list[LanguageEntry] = []
        if isinstance(raw_langs, list):
            for item in raw_langs:
                if not isinstance(item, dict):
                    continue
                code = str(item.get("code") or "").strip()
                locale_file = str(item.get("locale_file") or "").strip()
                if not code or not locale_file:
                    continue
                entries.append(
                    LanguageEntry(
                        code=code,
                        name=str(item.get("name") or code),
                        native_name=str(item.get("native_name") or item.get("name") or code),
                        locale_file=locale_file,
                        enabled=bool(item.get("enabled", True)),
                    )
                )

        self.available_languages = entries
        configured_default = str(lang_cfg.get("default_language") or "ko").strip()
        self.default_language_code = configured_default or "ko"

        target_code = (language_code or self.default_language_code).strip()
        selected = (
            next((e for e in entries if e.code == target_code and e.enabled), None)
            or next((e for e in entries if e.code == self.default_language_code and e.enabled), None)
            or next((e for e in entries if e.enabled), None)
        )

        if selected is not None:
            self.current_language_code = selected.code
            locale_path = self.base_dir / selected.locale_file
        else:
            self.current_language_code = target_code or "ko"
            locale_path = self.base_dir / "locales" / f"{self.current_language_code}.json"

        self.messages = self._read_json(locale_path)
        self.display_enable = self._read_json(self.display_enable_path)

    def _get_node(self, root: dict[str, Any], key_path: str) -> Any:
        cur: Any = root
        for part in key_path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur

    def get_raw(self, key_path: str, default: Any = None) -> Any:
        found = self._get_node(self.messages, key_path)
        return default if found is None else found

    def t(self, key_path: str, **kwargs: Any) -> str:
        val = self._get_node(self.messages, key_path)
        template = val if isinstance(val, str) else key_path
        if not kwargs:
            return template
        try:
            return template.format(**kwargs)
        except Exception:
            return template

    def is_enabled(self, section: str, key: str, default: bool = True) -> bool:
        sec_node = self.display_enable.get(section)
        if not isinstance(sec_node, dict):
            return default
        val = sec_node.get(key)
        if isinstance(val, bool):
            return val
        return default

    def get_tooltip_text(self, key: str, fmt: str | None = None) -> str:
        if not self.is_enabled("tooltips", key, default=True):
            return ""
        node = self.get_raw(f"tooltips.{key}")
        if not isinstance(node, dict):
            return ""
        if fmt:
            fmt_text = node.get(fmt)
            if isinstance(fmt_text, str) and fmt_text.strip():
                return fmt_text
        default_text = node.get("text")
        if isinstance(default_text, str) and default_text.strip():
            return default_text
        return ""