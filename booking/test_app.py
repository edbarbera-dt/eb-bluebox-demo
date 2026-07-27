import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app


class FakeSpan:
    def __init__(self):
        self.attributes = {}

    def set_attribute(self, key, value):
        self.attributes[key] = value


class FakeDevCycleClient:
    def __init__(self, variable):
        self.result = variable
        self.user = None

    def variable(self, user, key, default):
        self.user = user
        if key != "fast-booking-path" or default is not False:
            raise AssertionError("unexpected variable evaluation")
        return self.result


class FakeTransaction:
    def __init__(self):
        self.entered = False

    def __enter__(self):
        self.entered = True

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class FakeConnection:
    def __init__(self, results):
        self.results = iter(results)
        self.queries = []
        self.tx = FakeTransaction()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def transaction(self):
        return self.tx

    def execute(self, query, params):
        self.queries.append((query, params))
        return SimpleNamespace(fetchone=lambda: next(self.results))


class DevCycleBookingTest(unittest.TestCase):
    def setUp(self):
        self.original_client = app.devcycle_client

    def tearDown(self):
        app.devcycle_client = self.original_client

    def test_missing_sdk_preserves_original_incident_path(self):
        span = FakeSpan()
        app.devcycle_client = None

        with patch.object(app.trace, "get_current_span", return_value=span):
            enabled = app.evaluate_fast_booking(
                app.BookingRequest(seat_id=1, event_id=1, customer="demo-user"),
                "bluebox-demo",
            )

        self.assertTrue(enabled)
        self.assertEqual(
            span.attributes["devcycle.eval.reason"],
            "SDK_NOT_CONFIGURED",
        )

    def test_devcycle_value_and_targeting_metadata_reach_span(self):
        span = FakeSpan()
        variable = SimpleNamespace(
            value=False,
            isDefaulted=False,
            eval=SimpleNamespace(
                reason="TARGETING_MATCH",
                details="User Not Targeted",
                target_id="target-123",
            ),
        )
        client = FakeDevCycleClient(variable)
        app.devcycle_client = client

        with patch.object(app.trace, "get_current_span", return_value=span):
            enabled = app.evaluate_fast_booking(
                app.BookingRequest(seat_id=1, event_id=7, customer="demo-user"),
                "bluebox-demo",
            )

        self.assertFalse(enabled)
        self.assertEqual(client.user.user_id, "demo-user")
        self.assertEqual(
            client.user.customData,
            {"cohort": "bluebox-demo", "event_id": 7},
        )
        self.assertEqual(span.attributes["devcycle.variable.value"], False)
        self.assertEqual(
            span.attributes["devcycle.eval.reason"],
            "TARGETING_MATCH",
        )
        self.assertEqual(
            span.attributes["devcycle.eval.target_id"],
            "target-123",
        )

    def test_flag_selects_fast_or_safe_database_path(self):
        request = SimpleNamespace(headers={"X-Demo-Cohort": "bluebox-demo"})
        booking = app.BookingRequest(seat_id=1, event_id=1, customer="demo-user")

        with (
            patch.object(app, "evaluate_fast_booking", return_value=True),
            patch.object(app, "create_fast_booking", return_value="fast") as fast,
            patch.object(app, "create_safe_booking", return_value="safe") as safe,
        ):
            self.assertEqual(app.create_booking(booking, request), "fast")
            fast.assert_called_once_with(booking)
            safe.assert_not_called()

        with (
            patch.object(app, "evaluate_fast_booking", return_value=False),
            patch.object(app, "create_fast_booking", return_value="fast") as fast,
            patch.object(app, "create_safe_booking", return_value="safe") as safe,
        ):
            self.assertEqual(app.create_booking(booking, request), "safe")
            safe.assert_called_once_with(booking)
            fast.assert_not_called()

    def test_safe_path_locks_seat_in_transaction(self):
        booking = app.BookingRequest(seat_id=1, event_id=1, customer="demo-user")
        connection = FakeConnection(
            [
                {"seat_id": 1, "status": "available"},
                {"id": 10, "seat_id": 1},
            ]
        )

        with patch.object(app, "connect", return_value=connection) as connect:
            result = app.create_safe_booking(booking)

        connect.assert_called_once_with(autocommit=False)
        self.assertTrue(connection.tx.entered)
        self.assertIn("FOR UPDATE", connection.queries[0][0])
        self.assertEqual(result, {"id": 10, "seat_id": 1})


if __name__ == "__main__":
    unittest.main()
