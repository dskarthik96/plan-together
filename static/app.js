const copy = document.querySelector("#copy-link");
if (copy) {
  copy.addEventListener("click", async () => {
    const link = document.querySelector("#share-link");
    const status = document.querySelector("#share-status");
    try {
      await navigator.clipboard.writeText(link.value);
      status.textContent = "Link copied.";
    } catch {
      link.select();
      status.textContent = "Copy the selected link.";
    }
  });
}

const zone = document.querySelector("#plan-timezone");
if (zone) {
  if (!zone.value) {
    const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if ([...zone.options].some(option => option.value === browserZone)) zone.value = browserZone;
  }
  const updateMinimum = () => {
    const fields = document.querySelectorAll('input[type="datetime-local"]');
    if (!zone.value) {
      fields.forEach(field => field.removeAttribute("min"));
      return;
    }
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: zone.value, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(new Date(Date.now() + 60000));
    const local = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
    const minimum = `${local.year}-${local.month}-${local.day}T${local.hour}:${local.minute}`;
    fields.forEach(field => { field.min = minimum; });
  };
  zone.addEventListener("change", updateMinimum);
  updateMinimum();
}

const venue = document.querySelector("#plan-venue");
if (venue) {
  const map = document.querySelector("#venue-map");
  const updateMap = () => {
    const name = venue.value.trim();
    map.hidden = !name;
    if (name) map.href = "https://www.google.com/maps/search/?" + new URLSearchParams({ api: "1", query: name });
  };
  venue.addEventListener("input", updateMap);
  updateMap();
}
