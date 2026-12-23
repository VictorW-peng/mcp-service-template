from pathlib import Path


from app.modules import application
from app.extensions import BusinessApp


def test_checkout_template_application_only_registers_demo():
    root = Path(__file__).resolve().parents[1]
    if (root / "application.json").exists():
        return  # Derived copies are expected to replace the demo declaration.
    assert isinstance(application, BusinessApp)
    assert [module.name for module in application.modules] == ["demo"]


def test_core_does_not_import_the_example_package():
    root = Path(__file__).resolve().parents[1] / "src/app/core"
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "modules.equipment" not in text and "examples.equipment" not in text
