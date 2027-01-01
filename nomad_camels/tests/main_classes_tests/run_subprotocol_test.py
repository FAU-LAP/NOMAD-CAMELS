import json
import pathlib

import pytest

# protocol_class must be imported before run_subprotocol (circular import via
# load_save_functions), so keep this order.
from nomad_camels.main_classes.protocol_class import Measurement_Protocol
from nomad_camels.loop_steps.run_subprotocol import Run_Subprotocol
from nomad_camels.loop_steps import make_step_of_type
from nomad_camels.utility import load_save_functions, variables_handling

TAB = chr(9)


@pytest.fixture
def helper():
    from nomad_camels.utility import subprotocol_overview

    return subprotocol_overview


def _step(name, step_type="Wait", **extra):
    info = {"step_type": step_type, "name": name}
    info.update(extra)
    return info


def _write(path, loop_steps, description=""):
    data = {"description": description, "loop_steps": loop_steps}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return str(path)


def test_parent_overview_lists_active_subprotocol_steps(tmp_path, monkeypatch):
    touched = []

    def fail(*args, **kwargs):
        touched.append("called")
        raise AssertionError("the overview must not load or build steps")

    class Observer(dict):
        def __iter__(self):
            touched.append("iter")
            return super().__iter__()

        def items(self):
            touched.append("items")
            return super().items()

    monkeypatch.setattr(variables_handling, "devices", Observer(demo=object()))
    monkeypatch.setattr(make_step_of_type, "get_device_steps", fail)
    monkeypatch.setattr(make_step_of_type, "make_step", fail)
    monkeypatch.setattr(load_save_functions, "load_protocol", fail)
    other = _write(tmp_path / "other.cprot", [_step("OtherFileMarker")])
    nested = _step("NestedRun", "Run Subprotocol", prot_path=other)
    inner = [_step("InnerActive"), _step("InnerHidden", is_active=False)]
    steps = [
        _step("ActiveWaitAlpha", wait_time="2"),
        _step("Wärme_Beta"),
        _step("HiddenWaitOmega", is_active=False),
        nested,
        _step("OuterLoop", "For Loop", children=inner),
    ]
    sub = _write(tmp_path / "child.cprot", steps)
    info = {"prot_path": sub, "description": "StepDescription"}
    parent = Measurement_Protocol(
        loop_steps=[
            Run_Subprotocol(name="Sub", step_info=info),
            Run_Subprotocol(name="OffSub", step_info={**info, "is_active": False}),
        ]
    )
    text = parent.get_short_string()
    assert text.splitlines()[0] == f"Run Subprotocol 'Sub' - {sub} - StepDescription"
    assert TAB + "Wait 'ActiveWaitAlpha'" in text.splitlines()
    for shown in ("Wärme_Beta", "NestedRun", "OuterLoop", "InnerActive"):
        assert shown in text
    for hidden in ("HiddenWaitOmega", "InnerHidden", "OffSub", "OtherFileMarker"):
        assert hidden not in text
    assert touched == []


def test_nesting_and_size_are_bounded(helper, tmp_path, monkeypatch):
    own = tmp_path / "own.cprot"
    again = _step("Again", "Run Subprotocol", prot_path=str(own))
    _write(own, [_step("OwnMarker"), again])
    text = helper.get_subprotocol_overview(str(own))
    assert text.count("OwnMarker") == 1 and text.count("Again") == 1
    node = _step("Level25")
    for i in range(24, -1, -1):
        node = _step(f"Level{i}", "For Loop", children=[node])
    deep = helper.get_subprotocol_overview(_write(tmp_path / "deep.cprot", [node]))
    assert "'Level20'" in deep and "'Level21'" not in deep
    big = _write(tmp_path / "big.cprot", [_step(f"S{i}") for i in range(500)])
    assert len(helper.get_subprotocol_overview(big).splitlines()) == helper.MAX_LINES
    monkeypatch.setattr(helper, "MAX_BYTES", 10)
    assert helper.get_subprotocol_overview(big) == ""


def test_unreadable_or_malformed_files_give_empty_overview(helper, tmp_path):
    for bad in ("", None, str(tmp_path), str(tmp_path / "missing.cprot")):
        assert helper.get_subprotocol_overview(bad) == ""
    raw = {"bad.cprot": b"{not json", "list.cprot": b"[1, 2]"}
    raw["bytes.cprot"] = bytes([0xFF, 0xFE, 0x7B])
    for name, content in raw.items():
        (tmp_path / name).write_bytes(content)
        assert helper.get_subprotocol_overview(str(tmp_path / name)) == ""
    odd = _write(tmp_path / "odd.cprot", [1, None, "x", {"name": "Plain"}])
    assert helper.get_subprotocol_overview(odd).splitlines() == [TAB + " 'Plain'"]


def test_overview_reads_only_the_given_file(helper, tmp_path, monkeypatch):
    sub = _write(tmp_path / "side.cprot", [_step("Never", wait_time="__import__('os')")])
    before = (sorted(p.name for p in tmp_path.iterdir()), pathlib.Path(sub).read_bytes())
    opened = []
    real_open = open

    def spy(file, mode="r", *args, **kwargs):
        opened.append((file, mode))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(helper, "open", spy, raising=False)
    text = helper.get_subprotocol_overview(sub)
    after = (sorted(p.name for p in tmp_path.iterdir()), pathlib.Path(sub).read_bytes())
    assert "Never" in text and "__import__" not in text
    assert opened == [(sub, "r")]
    assert before == after
