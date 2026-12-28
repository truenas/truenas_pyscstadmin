"""
Tests for redaction of iSCSI CHAP credentials from log output.
"""

import logging
import traceback

import pytest

from scstadmin.exceptions import SCSTError
from scstadmin.parser import SCSTConfigParser
from scstadmin.readers import SCSTConfigurationReader
from scstadmin.redact import redact_text, redact_value
from scstadmin.sysfs import SCSTSysfs
from scstadmin.writers.target_writer import TargetWriter
from scstadmin.writers.utils import attrs_config_differs

IQN = "iqn.2005-10.org.freenas.ctl:t1"
MGMT_HELP = (
    "The following target driver attributes available: IncomingUser, OutgoingUser\n"
    "The following target attributes available: IncomingUser, OutgoingUser, allowed_portal\n"
)


@pytest.mark.parametrize(
    "attr_name,value,expected",
    [
        ("IncomingUser", "user1 secret123", "**REDACTED**"),
        ("OutgoingUser", "user1 secret123;user2 secret456", "**REDACTED**"),
        ("/sys/kernel/scst_tgt/targets/iscsi/IncomingUser", "user1 secret123", "**REDACTED**"),
        ("IncomingUser", None, None),
        ("allowed_portal", "10.0.0.1", "10.0.0.1"),
    ],
)
def test_redact_value(attr_name, value, expected):
    assert redact_value(attr_name, value) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            f"add_target_attribute {IQN} IncomingUser u1 secret123",
            f"add_target_attribute {IQN} IncomingUser **REDACTED**",
        ),
        (
            f"del_target_attribute {IQN} OutgoingUser u1 abcd;efghijkl",
            f"del_target_attribute {IQN} OutgoingUser **REDACTED**",
        ),
        (f"add_target {IQN} IncomingUser=u1 secret123", f"add_target {IQN} IncomingUser **REDACTED**"),
        ("IncomingUser12 u1 secret123", "IncomingUser12 **REDACTED**"),
        ("IncomingUser12", "IncomingUser12"),
        (f"add_target_attribute {IQN} allowed_portal 10.0.0.1", f"add_target_attribute {IQN} allowed_portal 10.0.0.1"),
    ],
)
def test_redact_text(text, expected):
    assert redact_text(text) == expected


@pytest.mark.parametrize(
    "mgmt_help,mgmt_writable",
    [(MGMT_HELP, True), (MGMT_HELP, False), ("", True)],
    ids=["chap-mgmt", "chap-mgmt-readonly", "no-chap-mgmt"],
)
@pytest.mark.parametrize(
    "credential,fragments",
    [
        ("chapuser qwertyuiopas==", ["chapuser", "qwertyuiopas"]),
        ("chapuser qwer tyui opas", ["chapuser", "qwer", "tyui", "opas"]),
    ],
)
def test_credentials_never_logged(tmp_path, caplog, credential, fragments, mgmt_writable, mgmt_help):
    config = SCSTConfigParser().parse_config_text(f"""
TARGET_DRIVER iscsi {{
    IncomingUser "{credential}"
    TARGET {IQN} {{
        IncomingUser "{credential}"
        OutgoingUser "{credential}"
    }}
}}
""")
    driver = tmp_path / "iscsi"
    target = driver / IQN
    target.mkdir(parents=True)
    mgmt = driver / "mgmt"
    mgmt.write_text(mgmt_help)
    if not mgmt_writable:
        mgmt.chmod(0o444)
    for path in (driver / "IncomingUser", target / "IncomingUser", target / "IncomingUser1"):
        path.write_text(f"{credential}0\n[key]\n")

    sysfs = SCSTSysfs()
    sysfs.SCST_TARGETS = str(tmp_path)
    writer = TargetWriter(sysfs, SCSTConfigurationReader(sysfs))
    attributes = config.drivers["iscsi"].targets[IQN].attributes

    with caplog.at_level(logging.DEBUG, logger="scstadmin"):
        writer.apply_config_driver_attributes(config)
        writer.set_target_attributes("iscsi", IQN, attributes)
        writer.update_target_attributes("iscsi", IQN, attributes, {"IncomingUser": credential + "1"})
        writer.update_target_attributes("iscsi", IQN, {}, {"IncomingUser": credential})
        writer._update_driver_mgmt_attribute("iscsi", "IncomingUser", "")
        attrs_config_differs(attributes, {}, entity_type="Target")

    assert "**REDACTED**" in caplog.text
    logged = "\n".join(record.getMessage() for record in caplog.records)
    for fragment in fragments:
        assert fragment not in logged.replace(str(tmp_path), "")


def test_chap_mgmt_commands_keep_credential(tmp_path):
    driver = tmp_path / "iscsi"
    (driver / IQN).mkdir(parents=True)
    mgmt = driver / "mgmt"
    mgmt.write_text("")
    sysfs = SCSTSysfs()
    sysfs.SCST_TARGETS = str(tmp_path)
    writer = TargetWriter(sysfs)

    writer._update_driver_mgmt_attribute("iscsi", "IncomingUser", "user1 sec ret")
    assert mgmt.read_text() == "add_attribute IncomingUser user1 sec ret"

    (driver / "IncomingUser").write_text("user1 sec ret\n[key]\n")
    writer._update_driver_mgmt_attribute("iscsi", "IncomingUser", "")
    assert mgmt.read_text() == "del_attribute IncomingUser user1 sec ret"

    (driver / IQN / "IncomingUser").write_text("user1 sec ret\n[key]\n")
    writer._remove_target_mgmt_attribute("iscsi", IQN, "IncomingUser")
    assert mgmt.read_text() == f"del_target_attribute {IQN} IncomingUser user1 sec ret"


def test_write_sysfs_error_redacts_path(tmp_path, caplog):
    path = tmp_path / "IncomingUser user1 secret123"
    path.mkdir()
    with caplog.at_level(logging.DEBUG, logger="scstadmin"):
        with pytest.raises(SCSTError) as e:
            SCSTSysfs().write_sysfs(str(path), "1", check_result=False)
    assert "IncomingUser **REDACTED**" in str(e.value)
    assert "secret123" not in str(e.value)
    assert "secret123" not in "".join(traceback.format_exception(e.value))
    assert "secret123" not in caplog.text
