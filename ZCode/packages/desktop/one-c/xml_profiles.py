"""Ordered Designer formats. Each profile describes the changes from its predecessor."""

from language import tr
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Profile:
    version: str
    compatibility: str
    # kind -> anchor in Properties -> ordered scalar defaults
    additions: dict = field(default_factory=dict)
    kinds: tuple = ()
    # new prefix -> (URI, prefix to insert before)
    namespaces: dict = field(default_factory=dict)
    # (owner, property) -> reversible spelling changes
    spellings: dict = field(default_factory=dict)
    added_values: dict = field(default_factory=dict)


FORM_INTERFACE = {"UsePurposes": {"UseInInterfaceCompatibilityMode": "Any"}}

PROFILES = (
    Profile("2.20", "Version8_3_27"),
    Profile(
        "2.21", "Version8_5_1",
        additions={
            "Configuration": {
                "DefaultCollaborationSystemUsersChoiceForm": {
                    "AuxiliaryReportForm": "",
                    "AuxiliaryReportVariantForm": "",
                    "AuxiliaryReportSettingsForm": "",
                    "AuxiliaryDynamicListSettingsForm": "",
                    "AuxiliaryDataHistoryChangeHistoryForm": "",
                    "AuxiliaryDataHistoryVersionDataForm": "",
                    "AuxiliaryDataHistoryVersionDifferencesForm": "",
                    "AuxiliaryCollaborationSystemUsersChoiceForm": "",
                },
                "AllowedIncomingShareRequestTypes": {
                    "MainClientApplicationWindowInterfaceVariant": "NavigationLeft",
                    "ClientApplicationTheme": "Auto",
                },
                "MainClientApplicationWindowMode": {"ClientApplicationWindowsOpenVariant": "OpenDataInDialogs"},
                "DefaultInterface": {"Caption": "", "ShortCaption": ""},
                "InterfaceCompatibilityMode": {"Version85InterfaceMigrationMode": "DontUse"},
            },
            "CommonForm": FORM_INTERFACE,
            "Form": FORM_INTERFACE,
            "EnumValue": {"Comment": {"Color": "auto"}},
            "Report": {"DefaultVariantForm": {"AuxiliaryVariantForm": ""}},
        },
        kinds=("PaletteColor",),
        added_values={("Configuration", "InterfaceCompatibilityMode"): (
            "Version8_5", "Version8_5EnableTaxi", "TaxiEnableVersion8_5",
        )},
        namespaces={"pal": ("http://v8.1c.ru/8.1/data/ui/colors/palette", "style")},
        spellings={
            ("Form", "WindowOpeningMode"): {"LockOwnerWindow": "LockOwner", "Independent": "DontBlock"},
            ("Configuration", "ConfigurationExtensionCompatibilityMode"): {"Version8_3_27": "Version8_5_1"},
        },
    ),
)
VERSIONS = tuple(p.version for p in PROFILES)


def route(source, target, profiles=PROFILES):
    versions = tuple(p.version for p in profiles)
    if len(set(versions)) != len(versions):
        raise ValueError(tr("Повтор версии XML в реестре"))
    for version in (source, target):
        if version not in versions:
            raise ValueError(tr("Нет профиля XML {version}. Доступны {join}", {'version': format(version), 'join': format(', '.join(versions))}))
    start, end = versions.index(source), versions.index(target)
    step = 1 if start <= end else -1
    return tuple(profiles[i] for i in range(start, end + step, step))


def active(version):
    # 读旧项目时保留基础规则；版本转换只接受明确注册的版本。
    return PROFILES[:VERSIONS.index(version) + 1] if version in VERSIONS else (PROFILES[0],)


def defaults(kind, values, version):
    for profile in active(version):
        for anchor, fields in profile.additions.get(kind, {}).items():
            # Name, Synonym and Comment are already emitted by the descriptor.
            if anchor != "Comment" and anchor not in values:
                raise ValueError(tr("Отсутствует свойство {kind}.{anchor}", {'kind': format(kind), 'anchor': format(anchor)}))
            after = 0 if anchor == "Comment" else list(values).index(anchor) + 1
            pairs = list(values.items())
            values = dict(pairs[:after] + list(fields.items()) + pairs[after:])
    return values
