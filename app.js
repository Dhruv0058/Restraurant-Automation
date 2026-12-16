'use strict';
const app = document.querySelector('#app');
const notice = document.querySelector('#notice');
const [screen, token] = location.pathname.split('/').filter(Boolean);
const floorLabel = {available: 'Available', occupied: 'Occupied', soon: 'Freeing soon', held: 'Held'};
const money = amount => '₹' + amount.toLocaleString('en-IN');
let timer;
let busy = false;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== false) node.setAttribute(key, value === true ? '' : String(value));
  }
  node.append(...children);
  return node;
}

function button(label, action, attrs = {}) {
  return el('button', {type: 'button', onclick: action, ...attrs}, label);
}

function announce(message) {
  clearTimeout(timer);
  notice.textContent = message;
  timer = setTimeout(() => { notice.textContent = ''; }, 6500);
}

let audioCtx = null;
function unlockAudio() {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return null;
  if (!audioCtx) audioCtx = new Ctx();
  if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
  try {
    const buf = audioCtx.createBuffer(1, 1, 22050);
    const src = audioCtx.createBufferSource();
    src.buffer = buf;
    src.connect(audioCtx.destination);
    src.start(0);
  } catch {}
  return audioCtx;
}
window.addEventListener('pointerdown', unlockAudio, {passive: true});
window.addEventListener('touchstart', unlockAudio, {passive: true});
window.addEventListener('keydown', unlockAudio, {passive: true});

function playTone(freq, startOffset, duration, type = 'sine', gainVal = 0.28) {
  const ctx = unlockAudio();
  if (!ctx) return;
  const run = () => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, ctx.currentTime + startOffset);
    gain.gain.setValueAtTime(0.001, ctx.currentTime + startOffset);
    gain.gain.exponentialRampToValueAtTime(gainVal, ctx.currentTime + startOffset + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + startOffset + duration);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(ctx.currentTime + startOffset);
    osc.stop(ctx.currentTime + startOffset + duration + 0.02);
  };
  if (ctx.state === 'suspended') ctx.resume().then(run).catch(() => {});
  else run();
}

function beepKitchen() {
  playTone(880, 0, 0.16, 'triangle', 0.32);
  playTone(1174.66, 0.18, 0.24, 'triangle', 0.32);
}

const kitchenQueue = [];
let kitchenPlaying = false;
function playNextKitchenSound() {
  if (kitchenPlaying || !kitchenQueue.length) return;
  kitchenPlaying = true;
  const tableNo = kitchenQueue.shift();
  const tableAudio = new Audio('/sounds/table-' + tableNo + '.mp3');
  const chimeAudio = new Audio('/sounds/chime.mp3');
  chimeAudio.onended = () => { kitchenPlaying = false; playNextKitchenSound(); };
  chimeAudio.onerror = () => { kitchenPlaying = false; playNextKitchenSound(); };
  tableAudio.onended = () => {
    chimeAudio.play().catch(() => { beepKitchen(); kitchenPlaying = false; playNextKitchenSound(); });
  };
  tableAudio.onerror = () => { beepKitchen(); kitchenPlaying = false; playNextKitchenSound(); };
  tableAudio.play().catch(() => { beepKitchen(); kitchenPlaying = false; playNextKitchenSound(); });
}

function beepKitchenTable(tableNo) {
  kitchenQueue.push(tableNo);
  playNextKitchenSound();
}

function beepPhone() {
  playTone(1046.5, 0, 0.18, 'square', 0.24);
  playTone(783.99, 0.22, 0.18, 'square', 0.24);
  playTone(1046.5, 0.44, 0.28, 'square', 0.26);
  if (navigator.vibrate) navigator.vibrate([250, 120, 250, 120, 400]);
}

async function api(path, data) {
  const response = await fetch('/api/' + path, data === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
  });
  const value = await response.json();
  if (!response.ok) throw Object.assign(new Error(value.error), {status: response.status});
  return value;
}

async function act(control, action) {
  if (busy) return;
  busy = true;
  control.disabled = true;
  try { await action(); }
  catch (error) { announce(error.message || 'Connection lost. Try again.'); }
  finally { busy = false; control.disabled = false; }
}

function heading(title, detail) {
  return el('div', {class: 'lead'}, el('h1', {}, title), el('p', {}, detail));
}

function randomID() {
  return Array.from(crypto.getRandomValues(new Uint8Array(18)),
                    n => n.toString(16).padStart(2, '0')).join('');
}

async function menu() {
  if (location.protocol === 'https:' && navigator.geolocation) {
    try {
      const pos = await new Promise((res, rej) => navigator.geolocation.getCurrentPosition(res, rej, {enableHighAccuracy: true, timeout: 8000}));
      await api('check-location', {lat: pos.coords.latitude, lon: pos.coords.longitude, accuracy: pos.coords.accuracy, gps_ts: pos.timestamp});
    } catch (e) {
      app.replaceChildren(heading('Location required', e?.message || 'Please allow Location permission inside Katani Vaishno Dhaba to view the menu.'));
      return;
    }
  }
  const path = 'table/' + encodeURIComponent(token);
  const model = await api(path);
  const validPhone = p => /^(?:\+?91[\s-]?)?[6-9]\d{9}$/.test(p.replace(/[\s-]/g, ''));
  const savedName = (localStorage.getItem('katani-cname') || '').trim();
  const savedPhone = (localStorage.getItem('katani-cphone') || '').trim();
  if (savedName.length < 2 || !validPhone(savedPhone)) {
    const nameInput = el('input', {type: 'text', placeholder: 'Enter your full name', value: savedName, maxlength: 80});
    const phoneInput = el('input', {type: 'tel', placeholder: '10-digit mobile number', value: savedPhone, maxlength: 15});
    const form = el('form', {class: 'panel'},
      el('h2', {}, 'Welcome to Table ' + model.table),
      el('p', {}, 'Please enter your name and valid mobile number to view the menu.'),
      el('label', {}, 'Your name', nameInput),
      el('label', {}, 'Mobile number', phoneInput),
      el('button', {class: 'primary full'}, 'Continue to menu'));
    form.addEventListener('submit', e => {
      e.preventDefault();
      const n = nameInput.value.trim();
      const p = phoneInput.value.trim();
      if (n.length < 2) return announce('Please enter your name.');
      if (!validPhone(p)) return announce('Invalid mobile number. Enter a valid 10-digit number.');
      localStorage.setItem('katani-cname', n);
      localStorage.setItem('katani-cphone', p);
      menu();
    });
    app.replaceChildren(heading('Katani Vaishno Dhaba', 'Table ' + model.table), form);
    return;
  }
  const storageKey = 'katani-cart-' + token;
  const saved = JSON.parse(sessionStorage.getItem(storageKey) || 'null');
  let pending = saved?.pending || null;
  let cart = pending || saved?.visit === model.visit ? (saved?.cart || []) : [];
  const meta = new Map(model.menu.map(item => [item.id, item]));
  const sections = [...new Set(model.menu.map(item => item.category))];
  let category = sections[0];
  let query = '';
  const search = el('input', {type: 'search', placeholder: 'Search dishes', 'aria-label': 'Search dishes',
    oninput: event => { query = event.target.value.trim().toLowerCase(); showMenu(); }});
  const list = el('div', {class: 'menu-list'});
  const nav = el('nav', {class: 'category-nav', 'aria-label': 'Menu categories'});
  const panel = el('aside', {class: 'panel cart', id: 'cart', 'aria-label': 'Your order'});
  const jump = el('a', {href: '#cart', class: 'jump'}, 'View order');
  const sitting = el('p', {class: 'pill'});
  const top = heading('Dine-in menu', 'Table ' + model.table + ' · Prices include GST');
  top.append(el('div', {class: 'row'}, sitting,
    button('Call waiter', event => act(event.currentTarget, async () => {
      await api('call-waiter', {table: model.table});
      announce('Waiter has been notified for Table ' + model.table + '.');
    }))));
  app.replaceChildren(top, el('div', {class: 'menu-layout'}, el('section', {}, search, nav, list), panel), jump);
  if (model.review) app.append(el('p', {class: 'lead'}, el('a', {href: model.review,
    target: '_blank', rel: 'noopener noreferrer'}, 'Review this branch on Google')));

  function persist() {
    sessionStorage.setItem(storageKey, JSON.stringify({visit: model.visit, cart, pending}));
  }

  function showMenu() {
    nav.querySelectorAll('button').forEach((b, i) => b.setAttribute('aria-pressed', String(!query && category === sections[i])));
    const items = model.menu.filter(item => item.price !== null && (query ? item.name.toLowerCase().includes(query) : item.category === category));
    list.replaceChildren(...items.map(item => {
      const variant = item.variants.length ? el('select', {'aria-label': item.name + ' option'},
        ...item.variants.map(option => el('option', {}, option))) : null;
      const text = el('div', {}, el('h3', {}, item.name),
        el('p', {class: 'price'}, item.price === null ? 'MRP · Ask staff' : money(item.price)));
      if (item.details) text.append(el('p', {}, item.details));
      if (item.category === 'Tandoori Snacks') text.append(el('small', {}, '3–10 pm IST'));
      if (variant) text.append(variant);
      const add = button(item.available ? 'Add' : 'Unavailable', () => {
        if (cart.length >= 50) return announce('The order can contain up to 50 lines.');
        cart.push({id: item.id, variant: variant?.value || '', quantity: 1, note: ''});
        persist();
        showCart();
        announce(item.name + ' added.');
      }, {disabled: !item.available || !model.visit || !!pending, 'aria-label': 'Add ' + item.name});
      return el('article', {class: 'dish'}, text, add);
    }));
    if (!items.length) list.append(el('p', {}, 'No dishes match your search.'));
  }

  function showCart() {
    sitting.textContent = model.visit ? 'Table open for orders' : 'Ask staff to open your table';
    const total = cart.reduce((sum, line) => sum + (meta.get(line.id)?.price || 0) * line.quantity, 0);
    jump.classList.toggle('visible', cart.length > 0);
    jump.textContent = 'View order · ' + money(total);
    panel.replaceChildren(el('h2', {}, 'Your order'));
    const receipt = sessionStorage.getItem('katani-last-' + token);
    if (receipt) panel.append(el('p', {}, el('a', {href: '/r/' + receipt}, 'View last order / bill')));
    if (!cart.length) {
      panel.append(el('p', {}, 'Add a dish to start.'));
      return;
    }
    const rows = cart.map((line, index) => {
      const item = meta.get(line.id);
      const name = item?.name || 'Unavailable dish';
      const qty = el('input', {type: 'number', min: 1, max: 20, value: line.quantity,
        'aria-label': 'Quantity for ' + name, disabled: !!pending, onchange: event => {
          line.quantity = Math.max(1, Math.min(20, Math.trunc(Number(event.target.value)) || 1));
          persist();
          showCart();
        }});
      const note = el('input', {maxlength: 160, value: line.note, placeholder: 'e.g. less spicy, no onion',
        disabled: !!pending, oninput: event => { line.note = event.target.value; persist(); }});
      const row = el('li', {}, el('strong', {}, name + (line.variant ? ' · ' + line.variant : '')),
        el('label', {}, 'Quantity', qty));
      if (line.id !== 'veg-thali') row.append(el('label', {}, 'Kitchen note (optional)', note));
      row.append(button('Remove', () => { cart.splice(index, 1); persist(); showCart(); },
                        {disabled: !!pending, 'aria-label': 'Remove ' + name}));
      return row;
    });
    const cName = el('input', {type: 'text', placeholder: 'Your name', value: localStorage.getItem('katani-cname') || '', maxlength: 80});
    const cPhone = el('input', {type: 'tel', placeholder: 'Contact number', value: localStorage.getItem('katani-cphone') || '', maxlength: 20});
    cName.addEventListener('input', () => localStorage.setItem('katani-cname', cName.value));
    cPhone.addEventListener('input', () => localStorage.setItem('katani-cphone', cPhone.value));
    const upsellIds = ['butter-naan', 'boondi-raita', 'sweet-lassi'];
    const upsells = upsellIds.map(id => model.menu.find(m => m.id === id && m.available && m.price !== null)).filter(Boolean);
    const upsellRow = upsells.length ? el('div', {style: 'margin-block:.6rem'},
      el('small', {}, 'Add with your meal:'),
      el('div', {class: 'row', style: 'margin-top:.3rem'}, ...upsells.map(u =>
        button('+ ' + u.name + ' (' + money(u.price) + ')', () => {
          cart.push({id: u.id, variant: u.variants[0] || '', quantity: 1, note: ''});
          persist();
          showCart();
        })))) : '';
    panel.append(el('ul', {}, ...rows), upsellRow,
      el('label', {}, 'Your name', cName),
      el('label', {}, 'Contact number', cPhone),
      el('p', {class: 'row spread'}, 'Total', el('strong', {}, money(total))));
    panel.append(button('Send to kitchen', event => act(event.currentTarget, async () => {
      if (!cName.value.trim() || !cPhone.value.trim()) return announce('Please enter your name and contact number.');
      const payload = {visit: model.visit, request_id: randomID(), customer_name: cName.value.trim(), customer_phone: cPhone.value.trim(), lines: cart};
      if (location.protocol === 'https:' && navigator.geolocation) {
        try {
          const pos = await new Promise((res, rej) => navigator.geolocation.getCurrentPosition(res, rej, {enableHighAccuracy: true, timeout: 6000}));
          payload.lat = pos.coords.latitude;
          payload.lon = pos.coords.longitude;
          payload.accuracy = pos.coords.accuracy;
          payload.gps_ts = pos.timestamp;
        } catch {
          return announce('Please allow Location permission to place an order.');
        }
      }
      try {
        const result = await api(path, payload);
        sessionStorage.setItem('katani-last-' + token, result.receipt);
        sessionStorage.removeItem(storageKey);
        location.assign('/r/' + result.receipt);
      } catch (error) {
        throw error;
      }
    }), {class: 'primary full', disabled: !model.visit}));
  }

  nav.append(...sections.map(name => button(name, () => {
    category = name;
    query = '';
    search.value = '';
    showMenu();
  })));
  showMenu();
  showCart();
  setInterval(async () => {
    if (busy) return;
    try {
      const latest = await api(path);
      if (busy) return;
      if (!model.visit && latest.visit && !pending && !cart.length) location.reload();
      if (model.visit && latest.visit !== model.visit && !pending) {
        model.visit = null;
        showMenu();
        showCart();
        announce('This sitting ended. Ask staff to open your table, then refresh.');
      }
      if (model.menu.some((item, i) => item.available !== latest.menu[i].available)) {
        model.menu = latest.menu;
        showMenu();
      }
    } catch { /* Keep the cart while offline. */ }
  }, 5000);
}

function lineList(lines, kitchenNotes = false) {
  return el('ul', {}, ...lines.map(line => {
    const unavail = line.available === false;
    return el('li', {class: unavail ? 'strike' : ''},
      line.quantity + ' × ' + line.name + (line.variant ? ' · ' + line.variant : '') + (unavail ? ' (Unavailable)' : ''),
      kitchenNotes && line.note ? el('div', {class: 'kitchen-note'}, line.note) : '');
  }));
}

async function receipt() {
  const path = 'receipt/' + encodeURIComponent(token);
  let model = await api(path);
  const order = el('section', {class: 'panel'});
  const bill = el('section', {class: 'panel'});
  const wrap = el('div', {class: 'receipt'}, heading('Table ' + model.table, 'Your dine-in order'), order, bill);
  const feedback = el('section', {class: 'panel no-print'}, el('h2', {}, 'Leave feedback'));
  wrap.append(feedback);
  if (model.review) feedback.append(el('p', {}, el('a', {href: model.review, target: '_blank', rel: 'noopener noreferrer'}, 'Review this branch on Google')));
  const privateForm = el('form');
  feedback.append(privateForm);
  const rating = el('select', {required: true}, el('option', {value: ''}, 'Choose a rating'),
    ...[5,4,3,2,1].map(value => el('option', {value}, value + ' / 5')));
  const message = el('textarea', {maxlength: 600, rows: 3});
  privateForm.append(el('label', {}, 'Private rating for staff', rating), el('label', {}, 'Private note (optional)', message),
    el('button', {class: 'primary'}, 'Send privately'));
  privateForm.addEventListener('submit', event => {
    event.preventDefault();
    act(privateForm.querySelector('button'), async () => {
      await api(path, {action: 'feedback', rating: Number(rating.value), message: message.value});
      privateForm.replaceChildren(el('p', {}, 'Private feedback sent to staff.'));
    });
  });
  if (model.feedback) privateForm.replaceChildren(el('p', {}, 'Private feedback sent to staff.'));
  app.replaceChildren(wrap);

  let alertedUnavail = false;
  function showOrder() {
    const unavailItems = model.order.lines.filter(l => l.available === false);
    const nodes = [
      el('h2', {}, 'Order status'),
      el('p', {class: 'pill', role: 'status'}, model.order.status)
    ];
    if (unavailItems.length) {
      if (!alertedUnavail) {
        alertedUnavail = true;
        beepPhone();
      }
      const ackKey = 'katani-ack-' + model.order.id;
      if (!localStorage.getItem(ackKey)) {
        const names = unavailItems.map(l => l.name + (l.variant ? ' (' + l.variant + ')' : '')).join(', ');
        nodes.push(el('div', {class: 'unavail-banner', role: 'alert'},
          el('h2', {}, 'Some items are unavailable'),
          el('p', {}, 'The kitchen could not provide: ' + names + '. You will not be billed for these items.'),
          el('div', {class: 'row'},
            button('Order something else', () => {
              localStorage.setItem(ackKey, '1');
              location.href = model.table_token ? '/t/' + encodeURIComponent(model.table_token) : '/';
            }, {class: 'primary'}),
            button('Keep remaining items', () => { localStorage.setItem(ackKey, '1'); showOrder(); }))));
      }
    }
    nodes.push(lineList(model.order.lines, true), el('strong', {}, 'Order total ' + money(model.order.total)));
    order.replaceChildren(...nodes);
  }
  function showBill() {
    bill.replaceChildren(el('h2', {}, 'Demo bill'));
    if (!model.bill) {
      bill.append(el('p', {}, 'The bill will appear here after staff closes your table.'));
      return;
    }
    const revKey = 'katani-rev-' + model.order.id;
    if (!localStorage.getItem(revKey) && model.feedback_rating >= 4) {
      localStorage.setItem(revKey, '1');
      const reviewUrl = model.review || 'https://www.google.com/search?q=Katani+Vaishno+Dhaba+Nabha+review';
      setTimeout(() => { location.href = reviewUrl; }, 3500);
    }
    const summary = el('ul', {}, ...model.bill.lines.map(line => {
      const unavail = line.available === false;
      return el('li', {class: unavail ? 'strike' : ''},
        line.quantity + ' × ' + line.name + (line.variant ? ' · ' + line.variant : '') +
        (unavail ? ' · Unavailable (₹0)' : ' · ' + money(line.price * line.quantity)));
    }));
    bill.append(summary, el('p', {}, el('strong', {}, 'Total ' + money(model.bill.total))),
      button('Download bill', () => {
        const w = 540, h = 960;
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        const ctx = c.getContext('2d');
        ctx.fillStyle = '#E5E5E5';
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = '#1F2421';
        ctx.textAlign = 'center';
        ctx.font = 'italic 600 30px Georgia, serif';
        ctx.fillText('Katani Vaishno Dhaba', w / 2, 76);
        ctx.font = '500 18px system-ui, sans-serif';
        ctx.fillStyle = '#5C6460';
        ctx.fillText('Circular Road, Mehs Gate · Nabha', w / 2, 108);
        ctx.fillText('Table ' + model.table + ' · Bill Receipt', w / 2, 138);
        ctx.strokeStyle = 'rgba(31, 36, 33, 0.2)';
        ctx.beginPath(); ctx.moveTo(48, 165); ctx.lineTo(w - 48, 165); ctx.stroke();
        let y = 210;
        ctx.textAlign = 'left';
        for (const l of model.bill.lines) {
          if (y > 800) break;
          const unavail = l.available === false;
          ctx.fillStyle = unavail ? '#7A827E' : '#1F2421';
          ctx.font = '500 20px system-ui, sans-serif';
          const label = `${l.quantity} x ${l.name}${l.variant ? ' (' + l.variant + ')' : ''}`;
          ctx.fillText(label.slice(0, 28), 48, y);
          ctx.textAlign = 'right';
          ctx.font = '700 21px system-ui, sans-serif';
          ctx.fillText(unavail ? 'Rs.0' : 'Rs.' + (l.price * l.quantity), w - 48, y);
          ctx.textAlign = 'left';
          y += 40;
        }
        ctx.strokeStyle = 'rgba(31, 36, 33, 0.25)';
        ctx.beginPath(); ctx.moveTo(48, h - 130); ctx.lineTo(w - 48, h - 130); ctx.stroke();
        ctx.fillStyle = '#1F2421';
        ctx.font = '700 21px system-ui, sans-serif';
        ctx.fillText('Total Bill', 48, h - 82);
        ctx.textAlign = 'right';
        ctx.font = '700 22px system-ui, sans-serif';
        ctx.fillText('Rs.' + model.bill.total, w - 48, h - 82);
        const a = document.createElement('a');
        a.href = c.toDataURL('image/png');
        a.download = 'Katani-Bill-Table-' + model.table + '.png';
        document.body.append(a);
        a.click();
        a.remove();
      }, {class: 'primary'}));
  }
  showOrder();
  showBill();
  const refresh = setInterval(async () => {
    if (busy || model.bill) return;
    try {
      const next = await api(path);
      const changed = next.order.step !== model.order.step;
      model = next;
      if (changed) showOrder();
      if (model.bill) { showBill(); clearInterval(refresh); }
    } catch { /* The last confirmed status remains visible. */ }
  }, 3000);
}

async function waiting() {
  const statusText = {
    requested: 'Waiting for staff confirmation',
    confirmed: 'Confirmed · Check in with staff at the entrance',
    seated: 'Seated · Scan the QR on your table to order',
    released: 'Request released by staff',
    expired: 'This hold expired'
  };
  if (token) {
    const path = 'wait/' + encodeURIComponent(token);
    let prior = '';
    async function refresh() {
      const booking = await api(path);
      if (booking.status === prior) return;
      prior = booking.status;
      const active = ['requested', 'confirmed'].includes(booking.status);
      const card = el('section', {class: 'panel'}, el('h2', {role: 'status'}, statusText[booking.status]),
        el('p', {}, 'Party of ' + booking.party), el('p', {}, 'Private reference: ' + token));
      if (active) card.append(el('p', {}, 'Hold ends at ' + new Intl.DateTimeFormat(
        'en-IN', {timeStyle: 'short', timeZone: 'Asia/Kolkata'}).format(new Date(booking.expires * 1000)) + ' IST.'));
      if (!active) card.append(el('a', {href: '/wait'}, 'See available tables'));
      app.replaceChildren(heading('Table ' + booking.table, 'Your entrance reservation'), card);
    }
    await refresh();
    const poll = setInterval(() => {
      if (['seated', 'released', 'expired'].includes(prior)) clearInterval(poll);
      else refresh().catch(error => announce(error.message));
    }, 4000);
    return;
  }

  const saved = JSON.parse(sessionStorage.getItem('katani-wait-pending') || 'null');
  const lastRef = sessionStorage.getItem('katani-wait-reference');
  let pending = saved;
  let serial = '';
  const grid = el('div', {class: 'table-grid'});
  const party = el('input', {type: 'number', min: 1, max: 99, value: saved?.party || 2, required: true});
  const panel = el('section', {class: 'panel'}, el('label', {}, 'Party size', party),
    el('p', {}, 'Choose an available or freeing-soon table. Staff confirms seating and fit for your party.'));
  const retry = button('Retry table request', event => submit(event.currentTarget), {class: 'primary'});
  retry.hidden = !saved;
  panel.append(retry);
  if (lastRef) panel.append(el('p', {}, el('a', {href: '/wait/' + lastRef}, 'View my reservation')));
  app.replaceChildren(heading('Find a table', 'Katani Vaishno Dhaba · Walk-in reservations'), panel, grid);

  function submit(control, table) {
    act(control, async () => {
      if (!pending && !party.reportValidity()) return;
      pending ||= {table, party: Number(party.value), request_id: randomID()};
      sessionStorage.setItem('katani-wait-pending', JSON.stringify(pending));
      retry.hidden = false;
      try {
        const result = await api('wait', pending);
        sessionStorage.setItem('katani-wait-reference', result.ref);
        sessionStorage.removeItem('katani-wait-pending');
        location.assign('/wait/' + result.ref);
      } catch (error) {
        if (error.status >= 400 && error.status < 500) {
          pending = null;
          sessionStorage.removeItem('katani-wait-pending');
          retry.hidden = true;
          serial = '';
        }
        throw error;
      }
    });
  }

  async function refresh() {
    if (busy) return;
    const rows = await api('wait');
    if (busy || serial === JSON.stringify(rows)) return;
    serial = JSON.stringify(rows);
    grid.replaceChildren(...rows.map(row => {
      const card = el('article', {class: 'table-card'}, el('div', {class: 'row spread'},
        el('h2', {}, 'Table ' + row.table), el('span', {class: 'pill state-' + row.state}, floorLabel[row.state])));
      if (['available', 'soon'].includes(row.state)) card.append(button('Request table',
        event => {
          if (pending) return announce('Retry your previous request first.');
          submit(event.currentTarget, row.table);
        }, {'aria-label': 'Request table ' + row.table}));
      return card;
    }));
  }
  await refresh();
  setInterval(() => refresh().catch(error => announce(error.message)), 4000);
}

async function staff() {
  const nextSteps = ['Start preparing', 'Mark ready', 'Mark served'];
  let boardKey = '';
  let activeRequest = 0;
  let signedIn = false;
  const wrap = el('div');
  app.replaceChildren(wrap);

  function login() {
    signedIn = false;
    boardKey = '';
    const password = el('input', {type: 'password', autocomplete: 'current-password', required: true});
    const submit = el('button', {class: 'primary'}, 'Sign in');
    const form = el('form', {class: 'panel'}, el('label', {}, 'Staff password', password), submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      act(submit, async () => {
        await api('staff/login', {password: password.value});
        signedIn = true;
        await update(true);
      });
    });
    wrap.replaceChildren(heading('Kitchen', 'Katani Vaishno Dhaba · Staff access'), form);
  }

  function render(board) {
    function action(label, payload, attrs = {}) {
      return button(label, event => act(event.currentTarget, async () => {
        await api('staff/action', payload);
        await update(true);
      }), attrs);
    }
    const feedback = el('details', {class: 'panel'}, el('summary', {}, 'Private feedback (' + board.feedback.length + ')'));
    feedback.open = wrap.querySelector('details')?.open || false;
    for (const entry of board.feedback) feedback.append(el('p', {},
      el('strong', {}, 'Table ' + entry.table_no + ' · ' + entry.rating + '/5 · ' + formatTime(entry.created)),
      entry.message ? ' — ' + entry.message : ''));
    const tableGrid = el('section', {class: 'table-grid', 'aria-label': 'Kitchen tables'});
    for (const table of board.tables) {
      const open = table.visit && !table.closed;
      const tableCard = el('article', {class: 'table-card'}, el('div', {class: 'row spread'},
        el('h2', {}, 'Table ' + table.number), el('span', {class: 'pill state-' + table.state}, floorLabel[table.state])));
      const tableAction = (label, name, extra = {}) =>
        action(label, {action: name, table: table.number, ...extra});
      const hold = table.reservation;
      if (hold) {
        const controls = el('div', {class: 'row'});
        if (hold.status === 'requested') controls.append(tableAction('Confirm', 'approve', {ref: hold.ref}));
        if (hold.status === 'confirmed' && table.state === 'available') {
          controls.append(tableAction('Seat party', 'seat', {ref: hold.ref}));
        }
        controls.append(tableAction('Release hold', 'release', {ref: hold.ref}));
        tableCard.append(el('section', {class: 'ticket'},
          el('h3', {}, (hold.status === 'requested' ? 'Requested' : 'Confirmed') + ' · Party of ' + hold.party),
          el('small', {}, 'Reference ' + hold.ref), controls));
      }
      if (!open) {
        if (table.closed) tableCard.append(el('p', {}, 'Last demo bill · ' + money(table.total)));
        if (table.state !== 'available') tableCard.append(tableAction('Mark available', 'available'));
        if (table.state === 'available' && !hold) tableCard.append(tableAction('Open table', 'open'));
      } else {
        if (table.state === 'occupied') tableCard.append(tableAction('Mark freeing soon', 'soon'));
        if (!table.orders.length) tableCard.append(el('p', {}, 'Waiting for orders'));
        for (const [index, order] of table.orders.entries()) {
          const ticket = el('section', {class: 'ticket'}, el('h3', {}, 'Order ' + (index + 1) + ' · ' + formatTime(order.created)),
            el('p', {class: 'pill'}, order.status));
          if (order.step === 0) {
            const checks = [];
            for (const [lineIdx, line] of order.lines.entries()) {
              const key = order.id + '-' + lineIdx;
              const cb = el('input', {type: 'checkbox'});
              cb.checked = itemChecks.has(key) ? itemChecks.get(key) : true;
              cb.addEventListener('change', () => itemChecks.set(key, cb.checked));
              checks.push(cb);
              ticket.append(el('label', {class: 'item-check'}, cb,
                el('span', {}, line.quantity + ' × ' + line.name + (line.variant ? ' · ' + line.variant : ''))),
                line.note ? el('div', {class: 'kitchen-note'}, line.note) : '');
            }
            ticket.append(button('Pick order', event => act(event.currentTarget, async () => {
              await api('staff/action', {
                action: 'advance', order: order.id, step: order.step,
                available: checks.map(c => c.checked)
              });
              await update(true);
            }), {class: 'primary'}));
          } else {
            ticket.append(lineList(order.lines, true));
            const rowBtns = el('div', {class: 'row'});
            if (order.step < 3) rowBtns.append(action(nextSteps[order.step],
              {action: 'advance', order: order.id, step: order.step}, {class: 'primary'}));
            rowBtns.append(button('Print KOT', () => {
              const w = window.open('', '_blank', 'width=340,height=520');
              if (!w) return;
              const itemsHtml = order.lines.filter(l => l.available !== false).map(l =>
                `<div><b>${l.quantity}x ${l.name}</b>${l.variant ? ' (' + l.variant + ')' : ''}${l.note ? '<br><i>Note: ' + l.note + '</i>' : ''}</div>`).join('');
              w.document.write(`<!doctype html><html><body style="font:14px monospace;width:58mm;margin:8px"><h3>KOT · Table ${table.number}</h3><p>${formatTime(order.created)}</p><hr>${itemsHtml}<hr><script>window.print();window.close();<\/script></body></html>`);
              w.document.close();
            }));
            ticket.append(rowBtns);
          }
          tableCard.append(ticket);
        }
        tableCard.append(el('p', {}, 'Table total · ' + money(table.total)),
          el('div', {class: 'row'},
            action(table.orders.length ? 'Close demo bill' : 'Close empty table', {action: 'close', visit: table.visit},
                   {disabled: table.orders.some(order => order.step < 3)}),
            (() => {
              const availTables = board.tables.filter(t => t.state === 'available');
              if (!availTables.length) return '';
              const sel = el('select', {style: 'width:auto'}, el('option', {value: ''}, 'Move to…'),
                ...availTables.map(t => el('option', {value: t.number}, 'Table ' + t.number)));
              sel.addEventListener('change', () => {
                if (!sel.value) return;
                act(sel, async () => {
                  await api('staff/action', {action: 'move_table', from_table: table.number, to_table: Number(sel.value)});
                  await update(true);
                });
              });
              return sel;
            })()));
      }
      tableGrid.append(tableCard);
    }
    const activeTables = board.tables.filter(t => t.state !== 'available').length;
    const pendingOrders = board.tables.reduce((s, t) => s + t.orders.filter(o => o.step < 3).length, 0);
    const liveTotal = board.tables.reduce((s, t) => s + (t.visit ? t.total : 0), 0);
    const dishCounts = {};
    for (const t of board.tables) for (const o of t.orders) for (const l of o.lines) {
      if (l.available !== false) dishCounts[l.name] = (dishCounts[l.name] || 0) + l.quantity;
    }
    const topDishes = Object.entries(dishCounts).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([n, q]) => `${n} (${q})`).join(', ');
    const summaryBar = el('div', {class: 'row', style: 'margin-bottom: 1.2rem'},
      el('span', {class: 'pill'}, 'Active tables: ' + activeTables),
      el('span', {class: 'pill'}, 'Pending orders: ' + pendingOrders),
      el('span', {class: 'pill'}, 'Live total: ' + money(liveTotal)),
      topDishes ? el('span', {class: 'pill'}, 'Top: ' + topDishes) : '');
    const waiterAlerts = Object.keys(board.waiter_calls || {}).length
      ? el('div', {class: 'unavail-banner'},
          el('h2', {}, 'Waiter requested'),
          ...Object.keys(board.waiter_calls).map(t => el('div', {class: 'row spread', style: 'margin-bottom:.4rem'},
            el('span', {}, 'Table ' + t + ' needs help'),
            button('Dismiss', event => act(event.currentTarget, async () => {
              await api('staff/action', {action: 'dismiss_waiter', table: Number(t)});
              await update(true);
            })))))
      : '';
    const soldSet = new Set(board.sold_out || []);
    const menuCtrl = el('details', {class: 'panel'},
      el('summary', {}, 'Menu availability (' + soldSet.size + ' hidden)'),
      el('div', {class: 'row', style: 'margin-top:.6rem'},
        ...(board.dishes || []).map(d => button((soldSet.has(d.id) ? 'Show: ' : 'Hide: ') + d.name,
          event => act(event.currentTarget, async () => {
            await api('staff/action', {action: 'toggle_dish', id: d.id});
            await update(true);
          }), soldSet.has(d.id) ? {class: 'primary'} : {}))));
    wrap.replaceChildren(el('div', {class: 'row spread'}, heading('Kitchen', 'Orders update automatically'),
      el('div', {class: 'row'},
        button('Download Excel', () => { location.href = '/api/staff/history'; }),
        button('Sign out', event => act(event.currentTarget, async () => { await api('staff/logout', {}); login(); })))),
      waiterAlerts, summaryBar, menuCtrl, feedback, tableGrid);
  }

  function formatTime(value) {
    return new Intl.DateTimeFormat('en-IN', {timeStyle: 'short', timeZone: 'Asia/Kolkata'}).format(new Date(value));
  }

function beepKitchenWaiter(tableNo) {
  const waiterAudio = new Audio('/sounds/waiter-' + tableNo + '.mp3');
  const chimeAudio = new Audio('/sounds/waiter-chime.mp3');
  waiterAudio.onended = () => chimeAudio.play().catch(() => {});
  waiterAudio.onerror = () => beepKitchen();
  waiterAudio.play().catch(() => beepKitchen());
}

const seenOrders = new Set();
let prevWaiterCalls = new Map();
  const itemChecks = new Map();
  let firstBoard = true;

  async function update(force = false) {
    if (busy && !force) return;
    const request = ++activeRequest;
    try {
      const board = await api('staff/board');
      if (request !== activeRequest || (busy && !force)) return;
      signedIn = true;
      const newTables = [];
      for (const table of board.tables) {
        for (const order of table.orders) {
          if (!seenOrders.has(order.id)) {
            seenOrders.add(order.id);
            if (!firstBoard && order.step === 0) newTables.push(table.number);
          }
        }
      }
      const calls = board.waiter_calls || {};
      const nextWaiter = new Map(Object.entries(calls));
      if (!firstBoard) {
        for (const [t, ts] of nextWaiter) {
          if (prevWaiterCalls.get(t) !== ts) beepKitchenWaiter(t);
        }
      }
      prevWaiterCalls = nextWaiter;
      firstBoard = false;
      for (const tableNo of newTables) beepKitchenTable(tableNo);
      const serial = JSON.stringify(board);
      if (serial !== boardKey) {
        boardKey = serial;
        render(board);
      }
    } catch (error) {
      if (request !== activeRequest) return;
      if (error.status === 401) login();
      else throw error;
    }
  }
  await update();
  setInterval(() => { if (signedIn) update().catch(error => announce(error.message)); }, 3000);
}

async function start() {
  if (screen === 't' && token) return menu();
  if (screen === 'r' && token) return receipt();
  if (screen === 'staff') return staff();
  if (screen === 'wait') return waiting();
  app.replaceChildren(heading('Order at your table', 'Scan the QR on your table to open the dine-in menu.'),
    el('div', {class: 'row'}, el('a', {href: '/wait'}, 'Find a table'),
      el('a', {href: '/staff'}, 'Staff kitchen')));
}
start().catch(error => app.replaceChildren(heading('Unable to open this page', error.message),
  button('Try again', () => location.reload())));

