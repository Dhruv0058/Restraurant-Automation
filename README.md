# Katani Vaishno Dhaba · Nabha

A local QR ordering and walk-in reservation demo for the Circular Road, Mehs Gate branch.

## Run the demo

1. From this folder, run \`python -B app.py\` to start the localhost server on port 8765.
2. Open **http://127.0.0.1:8765/staff** and sign in with the local staff password. For LAN access, set a private \`KATANI_STAFF_PASSWORD\` of at least 14 characters and explicitly run with \`--host 0.0.0.0\`.
3. Open **Katani-QR-Sheet.html** from this folder, print it at actual size and cut out the cards. The sheet points to the demo host address printed on each card. The images are also clickable for testing. A changed host address needs a regenerated sheet. The entrance card opens the waiting page, while cards 1–10 open menus for specific tables.
4. In the kitchen, **Open table** for a walk-in seated directly, or confirm and seat an entrance request. Scan the table card. Order dishes with quantities and separate kitchen notes, then follow the order page as staff moves it through Received, Preparing, Ready and Served. Add another order from the same table QR and close the demo bill after every ticket is served. The closed bill lists all dishes for that sitting. Use **Mark available** after guests leave.

### Entrance QR

The public page shows Available, Occupied, Freeing soon or Held for each table. Staff can mark a table **Freeing soon** and only mark it **Available** after the bill is closed and the party leaves. A request immediately holds the chosen table for up to 10 minutes pending staff confirmation. Confirmation gives the party 15 minutes from approval. Staff can release a hold early, or seat the party and open the table when it is available. Ask the party to show their private reservation page. Party size is supplied to staff to help judge fit. The demo assumes no table capacities.

### Change the address used in the QR sheet

The supplied HTML is self-contained. For regeneration, install OpenCV in a Python environment or use an existing OpenCV installation that has QRCodeEncoder. Then run from this folder:

```powershell
python qr_sheet.py --base-url http://192.168.1.10:8765
```

Replace the address if your host differs. The app creates the database on first run. Keep a backup of `data/katani.sqlite3` with the host stopped to preserve printed QR mappings and demo data. For a clean pilot install, generate and print the new deployment's QR sheet from its database and final HTTPS origin.

### Menu and reviews

The menu follows the supplied printed prices, inclusive of GST. The three MRP drinks/dessert entries display **Ask staff** and cannot be ordered until fixed prices are configured in the menu and the app restarts. Tandoori snacks are available 3–10 pm India time. The lunch/dinner hours printed on the menu are 11 am–10:30 pm. The demo controls general order access by staff opening a table. The printed takeaway packing option and delivery charge are outside dine-in billing. The bill is an itemized demo receipt.

The private feedback form writes to the kitchen's feedback inbox. Set `KATANI_REVIEW_URL` to the verified Nabha branch's exact Google Business Profile review link and restart to offer it on every guest's order page, independently of the private rating. The default leaves the external link disabled.

## Pilot handoff

Use the demo on a trusted local network. Before a public pilot, host behind HTTPS with a hardened deployment and staff login controls. Protect and back up the database, confirm item names, availability and prices with restaurant staff, verify the branch review link, confirm real invoice requirements and test the actual restaurant Wi-Fi and QR placements. The demo uses SQLite and direct browser polling. The host serves multiple browsers and persists orders locally.

