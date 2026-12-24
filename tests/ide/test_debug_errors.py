"""An error of a breakpoint condition is shown at its stop. 1C sends the stop and the error as two events."""

import base64
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from debug_session import DebugSession

TARGET = "<targetID><id>t</id><targetType>Server</targetType></targetID>"
STACK = (f"<result><cmdID>callStackFormed</cmdID>{TARGET}<callStack><lineNo>5</lineNo><presentation>"
         f"{base64.b64encode('Проба'.encode()).decode()}</presentation></callStack></result>")
ERROR = (f"<result><cmdID>rteOnBPConditionProcessing</cmdID>{TARGET}<errorInfo><exception>"
         "<descr>Переменная не определена</descr></exception></errorInfo></result>")


class ConditionError(unittest.TestCase):
    def listen(self, *replies):
        session = DebugSession("x", dict(owner="main", base=dict(name="Проба")), [])
        session.types, session.users = ["Server"], set()
        replies = iter(replies)

        def ping(_):
            events = next(replies, None)
            if events is None:
                session.done.set()
            return ElementTree.fromstring(f"<response>{events or ''}</response>")

        session.http = Mock(send=ping)
        session.listen()
        return session

    def test_any_order(self):
        for events in (STACK + ERROR, ERROR + STACK):
            session = self.listen(events)
            self.assertEqual(session.stops["t"]["error"], "Переменная не определена")
            self.assertEqual(session.error, "")

    def test_next_stop_has_no_old_error(self):
        self.assertEqual(self.listen(STACK + ERROR, STACK).stops["t"]["error"], "")


if __name__ == "__main__":
    unittest.main()
