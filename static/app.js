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
