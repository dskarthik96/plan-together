from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import create_app


class PlanTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({
            "TESTING": True, "SECRET_KEY": "test-only",
            "DATABASE": str(Path(directory.name) / "test.sqlite3"),
        })
        self.organizer = self.app.test_client()
        self.guest = self.app.test_client()

    def post(self, client, path, **data):
        client.get("/")
        with client.session_transaction() as browser:
            data["csrf"] = browser["csrf"]
        return client.post(path, data=data)

    def create(self, venue=""):
        response = self.post(
            self.organizer, "/plans", title="Dinner meetup", timezone="Tokyo",
            budget="¥3,000", venue=venue, time_0="2027-01-10T18:00",
            time_1="2027-01-11T18:00", time_2="2027-01-12T18:00",
        )
        self.assertEqual(response.status_code, 303)
        return response.headers["Location"]

    def test_share_vote_edit_and_confirm(self):
        path = self.create()
        self.assertIn(b"Dinner meetup", self.guest.get(path).data)
        for votes in (("no", "yes", "maybe"), ("no", "maybe", "yes")):
            response = self.post(self.guest, path + "/vote", name="Guest",
                                 **{f"vote_{i}": vote for i, vote in enumerate(votes)})
            self.assertEqual(response.status_code, 303)
        page = self.organizer.get(path).text
        self.assertIn("1 reply", page)
        availability = page.split("<h2>Availability</h2>", 1)[1]
        self.assertLess(availability.index("12 Jan"), availability.index("11 Jan"))
        self.assertEqual(self.post(self.guest, path + "/confirm", position=2).status_code, 403)
        self.assertEqual(self.post(self.organizer, path + "/confirm", position=2).status_code, 303)
        self.assertIn("Confirmed time", self.guest.get(path).text)
        self.assertEqual(self.post(self.guest, path + "/vote", name="Guest",
                                   vote_0="yes", vote_1="yes", vote_2="yes").status_code, 409)

    def test_attendance_dashboard_is_private_and_counts_completed_visits(self):
        self.guest.get("/")
        with self.guest.session_transaction() as browser:
            attendance = f"attendance_{browser['visitor']}"

        for status in ("1", "0", "1", ""):
            path = self.create(venue="Cafe & Bar, Shibuya")
            self.assertIn("Cafe+%26+Bar%2C+Shibuya", self.guest.get(path).text)
            vote = self.post(self.guest, path + "/vote", name="Ari",
                             vote_0="yes", vote_1="maybe", vote_2="no")
            self.assertEqual(vote.status_code, 303)
            self.assertEqual(self.post(self.organizer, path + "/attendance").status_code, 409)
            self.assertEqual(self.post(self.organizer, path + "/confirm", position=0).status_code, 303)
            self.assertEqual(self.post(self.guest, path + "/attendance").status_code, 403)
            self.assertNotIn("Record attendance", self.guest.get(path).text)
            if status:
                saved = self.post(self.organizer, path + "/attendance", **{attendance: status})
                self.assertEqual(saved.status_code, 303)

        page = self.organizer.get("/dashboard")
        self.assertIn("60% estimated", page.text)
        self.assertIn("2 of 3 recorded outings attended", page.text)
        self.assertIn("3 visits", page.text)
        self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertNotIn("Ari", self.guest.get("/dashboard").text)
        self.assertNotIn("Cafe", self.guest.get("/dashboard").text)

    def test_duplicate_options_and_missing_csrf(self):
        self.assertEqual(self.organizer.post("/plans").status_code, 400)
        response = self.post(self.organizer, "/plans", title="Dinner", timezone="Tokyo",
                             time_0="2027-01-10T18:00", time_1="2027-01-10T18:00",
                             time_2="2027-01-12T18:00")
        self.assertEqual(response.status_code, 400)
        self.assertIn("three different", response.text)


if __name__ == "__main__":
    unittest.main()
