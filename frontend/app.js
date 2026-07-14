const API = '/api';

const eventsEl = document.getElementById('events');
const seatsSection = document.getElementById('seats-section');
const seatsEl = document.getElementById('seats');
const seatsTitle = document.getElementById('seats-title');
const toastEl = document.getElementById('toast');

let currentEvent = null;

function toast(msg, kind) {
  toastEl.textContent = msg;
  toastEl.className = `toast show ${kind || ''}`;
  setTimeout(() => { toastEl.className = 'toast'; }, 3500);
}

async function loadEvents() {
  const res = await fetch(`${API}/events`);
  const events = await res.json();
  eventsEl.innerHTML = '';
  events.forEach((ev) => {
    const card = document.createElement('button');
    card.className = 'event-card';
    card.innerHTML = `
      <h3>${ev.name}</h3>
      <p>${ev.venue}</p>
      <time>${new Date(ev.starts_at).toLocaleString()}</time>`;
    card.onclick = () => loadSeats(ev);
    eventsEl.appendChild(card);
  });
}

async function loadSeats(ev) {
  currentEvent = ev;
  seatsTitle.textContent = `${ev.name} — pick a seat`;
  seatsSection.hidden = false;
  const res = await fetch(`${API}/events/${ev.id}/seats`);
  const seats = await res.json();
  seatsEl.innerHTML = '';
  seats.forEach((s) => {
    const seat = document.createElement('button');
    seat.className = `seat ${s.status}`;
    seat.textContent = `${s.row_label}${s.seat_num}`;
    seat.disabled = s.status !== 'available';
    seat.onclick = () => book(s);
    seatsEl.appendChild(seat);
  });
}

async function book(seat) {
  try {
    const res = await fetch(`${API}/bookings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        seat_id: seat.seat_id,
        event_id: currentEvent.id,
        customer: 'web-demo',
      }),
    });
    const data = await res.json();
    if (res.ok) {
      toast(`Booked ${seat.row_label}${seat.seat_num} — payment ${data.payment?.status || 'ok'}`, 'ok');
    } else {
      toast(`Could not book ${seat.row_label}${seat.seat_num}: ${data.detail || data.reason || data.error || res.status}`, 'err');
    }
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  loadSeats(currentEvent);
}

loadEvents();
