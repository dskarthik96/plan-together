from pathlib import Path
from tempfile import TemporaryDirectory
import re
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
        if path.endswith("/vote") and "revision" not in data:
            page = client.get(path.removesuffix("/vote")).text
            match = re.search(r'name="revision" value="([^"]+)"', page)
            data["revision"] = match.group(1) if match else ""
        client.get("/")
        with client.session_transaction() as browser:
            data["csrf"] = browser["csrf"]
        return client.post(path, data=data)

    def create(self, venue=""):
        response = self.post(
            self.organizer, "/plans", title="Dinner meetup", timezone="Asia/Tokyo",
            budget="¥3,000", venue=venue, time_0="2099-01-10T18:00",
            time_1="2099-01-11T18:00", time_2="2099-01-12T18:00",
        )
        self.assertEqual(response.status_code, 303)
        return response.headers["Location"]

    def test_share_vote_and_confirm(self):
        path = self.create()
        self.assertIn(b"Dinner meetup", self.guest.get(path).data)
        votes = {"vote_0": "no", "vote_1": "maybe", "vote_2": "yes"}
        response = self.post(self.guest, path + "/vote", name="Guest", **votes)
        self.assertEqual(response.status_code, 303)
        self.assertIn("Your reply", self.guest.get(path).text)
        self.assertEqual(self.post(self.guest, path + "/vote", name="Guest", **votes).status_code, 409)
        page = self.organizer.get(path).text
        self.assertIn("1 reply", page)
        self.assertIn("Suggested time", page)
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
                saved = self.post(self.organizer, path + "/attendance", **{attendance: status, "notes": "Private outing recap"})
                self.assertEqual(saved.status_code, 303)

        page = self.organizer.get("/dashboard")
        self.assertIn("60% estimated", page.text)
        self.assertIn("2 of 3 recorded outings attended", page.text)
        self.assertIn("3 visits", page.text)
        self.assertIn("Private outing recap", page.text)
        self.assertNotIn("Private outing recap", self.guest.get(path).text)
        self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertNotIn("Ari", self.guest.get("/dashboard").text)
        self.assertNotIn("Cafe", self.guest.get("/dashboard").text)

    def test_past_times_and_organizer_edit(self):
        path = self.create()
        fields = dict(title="Dinner update", timezone="Asia/Tokyo", venue="Cafe in Tokyo",
                      time_0="2099-01-10T18:00", time_1="2099-01-11T18:00",
                      time_2="2099-01-13T18:00")
        self.assertEqual(self.guest.get(path + "/edit").status_code, 403)
        self.assertEqual(self.post(self.guest, path + "/edit", **fields).status_code, 403)
        past = self.post(self.organizer, "/plans", **(fields | {"time_0": "2000-01-01T12:00"}))
        self.assertEqual(past.status_code, 400)
        guest_vote = dict(name="Guest", vote_0="yes", vote_1="no", vote_2="maybe")
        first_page = self.guest.get(path).text
        revision = re.search(r'name="revision" value="([^"]+)"', first_page).group(1)
        self.assertEqual(self.post(self.guest, path + "/vote", **guest_vote).status_code, 303)
        self.assertEqual(self.post(self.organizer, path + "/edit", **fields).status_code, 303)
        self.assertIn("Dinner update", self.guest.get(path).text)
        self.assertIn("0 replies", self.organizer.get(path).text)
        self.assertEqual(self.post(self.guest, path + "/vote", revision=revision, **guest_vote).status_code, 409)
        self.assertEqual(self.post(self.guest, path + "/vote", **guest_vote).status_code, 303)

    def test_organizer_can_reopen_polls_from_home_and_dashboard(self):
        path = self.create()
        homepage = self.organizer.get("/")
        self.assertIn("Your polls", homepage.text)
        self.assertIn(f'href="{path}">View results', homepage.text)
        self.assertNotIn("Possible times", homepage.text)
        self.assertIn("Possible times", self.organizer.get("/?new=1").text)
        self.assertNotIn("Dinner meetup", self.guest.get("/").text)
        self.assertIn(f'href="{path}">View results', self.organizer.get("/dashboard").text)
        self.assertIn(f'value="http://localhost{path}"', self.organizer.get(path).text)
        self.assertEqual(self.post(self.organizer, path + "/confirm", position=0).status_code, 303)
        self.assertIn("Confirmed ·", self.organizer.get("/").text)
        self.assertIn(f'value="http://localhost{path}"', self.organizer.get(path).text)

    def test_duplicate_options_and_missing_csrf(self):
        self.assertEqual(self.organizer.post("/plans").status_code, 400)
        response = self.post(self.organizer, "/plans", title="Dinner", timezone="Asia/Tokyo",
                             time_0="2099-01-10T18:00", time_1="2099-01-10T18:00",
                             time_2="2099-01-12T18:00")
        self.assertEqual(response.status_code, 400)
        self.assertIn("three different", response.text)


if __name__ == "__main__":
    unittest.main()
