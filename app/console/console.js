const statusMessage = document.querySelector("#status");
const result = document.querySelector("#result");

async function checkStatus() {
  statusMessage.textContent = "Checking database readiness…";
  try {
    const response = await fetch("/readyz");
    statusMessage.textContent = response.ok ? "Database reachable through Signal Relay." : "Database readiness check failed.";
  } catch {
    statusMessage.textContent = "Unable to reach the service.";
  }
}

document.querySelector("#refresh").addEventListener("click", checkStatus);
document.querySelector("#lookup").addEventListener("submit", async (event) => {
  event.preventDefault();
  const id = document.querySelector("#event-id").value;
  result.textContent = "Looking up event…";
  try {
    const response = await fetch("/events/" + encodeURIComponent(id));
    if (!response.ok) {
      result.textContent = response.status === 404 ? "Event not found." : "Event lookup failed.";
      return;
    }
    const data = await response.json();
    result.textContent = `Event ${data.id}\nReceived ${data.received_at}`;
  } catch {
    result.textContent = "Unable to reach the service.";
  }
});

checkStatus();
