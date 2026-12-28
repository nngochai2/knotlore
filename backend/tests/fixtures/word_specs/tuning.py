"""The files to tune rules and prompts against. All invented.

`mixed_folder/` is one shared drive with a folder per team, each writing
requirements its own way. See README.md for the layouts and conventions.
"""

from __future__ import annotations

from .writer import LEFT, UP, Section, Spec, Writer


def library_lending(w: Writer) -> None:
    w.heading("Library lending rules")
    w.para("These rules apply to every branch.")
    w.table(
        ["ID", "Requirement"],
        [
            ("BR01", "A member may have ten books on loan at once."),
            ("BR02", "A loan lasts 21 days."),
            ("BR03", 'A loan can be renewed twice unless another member has placed a "hold request".'),
            ("BR04", "Reference books cannot be borrowed."),
            ("BR05", "A member with unpaid fines cannot borrow."),
        ],
        read=(0, 1),
    )


def parking_permits(w: Writer) -> None:
    w.heading("Parking permits")
    w.table(
        ["ID", "Description", "Category", "Priority"],
        [
            ("REQ-001", "Residents apply for one permit per vehicle.", "Permits", "High"),
            ("REQ-002", "The fee depends on the vehicle's length.", "Fees", "High"),
            ("REQ-003", "A permit expires after twelve months.\nA reminder is sent 30 days before.", "Permits", "Medium"),
            ("REQ-004", "Visitor permits last one day.", "Permits", "Low"),
            ("REQ-005", "Refunds are calculated per full month left.", "Fees", "Low"),
        ],
        read=(0, 1),
    )


def ferry_booking(w: Writer) -> None:
    w.heading("Ferry booking")
    w.table(
        ["Priority", "Ref", "Statement", "Owner"],
        [
            ("Must", "FB-1", "A booking names every passenger.", "Sales"),
            ("Must", "FB-2", "Vehicle height is asked before a deck is offered.", "Operations"),
            ("Should", "FB-3", "A sailing can be changed up to two hours before departure.", "Sales"),
            ("Could", "FB-4", "Returning passengers are offered their last cabin.", "Sales"),
        ],
        read=(1, 2),
    )
    w.heading("Traceability", level=2)
    w.table(["Ref", "Test case"], [("FB-1", "TC-11"), ("FB-2", "TC-12"), ("FB-3", "TC-14")])


def museum_ticketing(w: Writer) -> None:
    w.heading("Museum ticketing")
    w.para("Requirements are grouped by module.")
    w.table(
        ["Module", "Requirement ID", "Description"],
        [
            ("Kiosk", "MT-UI-101", "The kiosk sells timed entry tickets."),
            ("Kiosk", "MT-UI-102", "Card payment is the only payment at the kiosk."),
            ("Gate", "MT-UI-103", "A ticket opens the gate once."),
            ("Gate", "MT-UI-104", "Members pass without a ticket."),
            ("Office", "MT-UI-105", "Staff can void a ticket sold in error."),
        ],
        read=(1, 2),
    )


def greenhouse_control(w: Writer) -> None:
    w.heading("Greenhouse control")
    w.heading("Climate")
    w.requirement_heading(
        "BR-7", "BR-7 Ventilation", "Ventilation", ["Roof vents open when the air is warmer than 28 degrees."]
    )
    w.requirement_heading(
        "BR-8",
        "BR-8 Heating",
        "Heating",
        ["Heating starts below 12 degrees.", "It stops again at 15 degrees."],
    )
    w.heading("Records")
    w.requirement_heading("BR-9", "BR-9 Audit", "Audit", ["Every change to a set point is kept with who made it."])
    w.requirement_heading("BR-10", "BR-10 Export", "Export", ["A week of readings can be downloaded."])


def bike_share(w: Writer) -> None:
    w.heading("Bike share stations")
    w.para("Each requirement has its own section.")
    w.heading("Renting")
    w.requirement_heading(
        "REQ-1", "REQ-1: Unlocking a bike", "Unlocking a bike", ["A rider unlocks a bike with the app or a card."]
    )
    w.requirement_heading(
        "REQ-2",
        "REQ-2: Time limit",
        "Time limit",
        ["The first 30 minutes are free.", "After that a fee is charged for each started quarter hour."],
    )
    w.heading("Maintenance")
    w.requirement_heading(
        "REQ-3", "REQ-3: Reporting damage", "Reporting damage", ["A damaged bike is locked until it is checked."]
    )
    w.requirement_heading(
        "REQ-4", "REQ-4: Rebalancing", "Rebalancing", ["A station under two bikes is listed for refilling."]
    )


def appointment_reminders(w: Writer) -> None:
    w.heading("Appointment reminders")
    for req_id, name, text, priority in (
        ("AR-01", "Day before", "A reminder is sent the day before an appointment.", "High"),
        ("AR-02", "Quiet hours", "No message is sent between 9 pm and 8 am.", "High"),
        ("AR-03", "Cancelling", "A patient can cancel by replying to the reminder.", "Medium"),
        ("AR-04", "No mobile", "Patients without a mobile number are listed for a phone call.", "Low"),
    ):
        w.heading(name, level=2)
        w.card(
            [("ID", req_id), ("Name", name), ("Description", text), ("Priority", priority)],
            req_id,
            text,
        )


def warehouse_picking(w: Writer) -> None:
    w.heading("Warehouse picking")
    w.heading("Pick lists", level=2)
    for req_id, text in (
        ("WH-1", "A pick list is ordered by aisle."),
        ("WH-2", "Heavy items are picked first."),
        ("WH-3", "A short pick is recorded with a reason."),
    ):
        w.item(req_id, f"{req_id}: {text}", text)
    w.heading("Packing", level=2)
    for req_id, text in (
        ("WH-4", "Fragile items are packed in a separate box."),
        ("WH-5", "Each box carries one label."),
    ):
        w.item(req_id, f"{req_id}: {text}", text)
    w.heading("Out of scope", level=2)
    w.bullets("Returns", "Stock counting")


def release_log(w: Writer) -> None:
    w.heading("Release log")
    w.table(
        ["Version", "Date", "Author", "Change"],
        [
            ("1.0", "2026-02-02", "R. Okafor", "First release"),
            ("1.1", "2026-03-15", "R. Okafor", "Corrected the pick order in WH-1"),
            ("1.2", "2026-05-20", "T. Lind", "Added packing rules"),
        ],
    )
    w.heading("Change requests")
    w.table(
        ["ID", "Summary", "Status"],
        [
            ("CR-101", "Print pick lists in larger type", "Done"),
            ("CR-102", "Add a second label printer", "Open"),
            ("CR-103", "Rename aisle 9", "Rejected"),
        ],
    )


def order_intake_german(w: Writer) -> None:
    w.heading("Bestellannahme")
    w.para("Die folgenden Anforderungen gelten für alle Filialen.")
    w.table(
        ["Nr.", "Kennung", "Anforderung"],
        [
            ("1", "ANF-01", "Eine Bestellung wird bis 16 Uhr für den nächsten Tag angenommen."),
            ("2", "ANF-02", "Jede Bestellung nennt eine Abholfiliale."),
            ("3", "ANF-03", "Für Torten ist eine Anzahlung nötig."),
            ("4", "ANF-04", "Allergene werden auf dem Abholschein gedruckt."),
            ("5", "ANF-05", "Nicht abgeholte Ware wird am Folgetag storniert."),
        ],
        read=(1, 2),
    )


def book_reservations_japanese(w: Writer) -> None:
    w.heading("図書予約")
    w.table(
        ["要件ID", "内容"],
        [
            ("YYK-01", "利用者は一度に五冊まで予約できる。"),
            ("YYK-02", "本が届いたら利用者にメールで知らせる。"),
            ("YYK-03", "取り置き期間は七日間とする。"),
            ("YYK-04", "期限を過ぎた予約は自動的に取り消す。"),
        ],
        read=(0, 1),
    )


def canteen_menus(w: Writer) -> None:
    w.heading("Canteen menus")
    w.table(
        None,
        [
            ("CM_1", "The week's menu is published on Friday."),
            ("CM_2", "Each dish lists its allergens."),
            ("CM_3", "A vegetarian dish is offered every day."),
            ("CM_4", "Prices are shown with and without the staff discount."),
        ],
        read=(0, 1),
    )


def choir_membership(w: Writer) -> None:
    w.heading("Choir membership")
    w.table(
        ["Area", "ID", "Requirement"],
        [
            Section("Joining"),
            ("Members", "CH-1", "A new singer has a trial month."),
            (UP, "CH-2", "A voice part is recorded after the trial."),
            Section("Fees"),
            ("Money", "CH-3", "Fees are collected each term."),
            (UP, "CH-4", "Students pay half."),
            (UP, "CH-5", "A missed payment is reminded once."),
            (UP, UP, "A second missed payment goes to the treasurer."),
        ],
        read=(1, 2),
    )


def allotment_gardens(w: Writer) -> None:
    w.heading("Allotment gardens")
    w.table(
        ["ID", "Requirement", "Owner", "Note"],
        [
            ("AG01", "Plots are let for one season.", "Secretary", ""),
            ("AG02", "", "Treasurer", "Wording still open"),
            ("AG03", "A waiting list is kept in date order.", "", ""),
            ("AG04", "Water is turned off from November.", "Warden", "Weather permitting"),
            ("AG05", "", "", ""),
        ],
        read=(0, 1),
    )


def cinema_kiosk(w: Writer) -> None:
    w.heading("Cinema kiosk")
    w.table(
        ["ID", "Requirement"],
        [
            ("FR-01", "The kiosk lists today's screenings."),
            ("FR-02", "Seats are chosen on a plan of the room."),
            ("BR-01", "A child ticket needs an adult ticket in the same order."),
            ("BR-02", "Sales stop ten minutes after a film starts."),
            ("FR-03", "A receipt can be sent by email."),
            ("NFR-01", "The screen responds within one second."),
            ("NFR-02", "The kiosk keeps selling for an hour without a network."),
        ],
        read=(0, 1),
    )


def recycling_centre(w: Writer) -> None:
    w.heading("Recycling centre")
    w.para("Version 2. Numbering follows the tender document.")
    w.heading("3 Site operation")
    w.heading("3.1 Entry", level=2)
    w.numbered("3.1.1", "The system shall read the number plate at the gate.")
    w.numbered("3.1.2", "The system shall refuse vehicles over 3.5 tonnes.")
    w.heading("3.2 Weighing", level=2)
    w.numbered("3.2.1", "The system shall record the weight on arrival and on leaving.")
    w.numbered("3.2.2", "The system shall charge for rubble by the difference in weight.")
    w.numbered("3.2.3", "The system shall print a slip when the difference exceeds 500 kg.")


def swimming_pool(w: Writer) -> None:
    w.para("Pool operations: functional requirements")
    w.auto_numbered(0, "Admission", heading=True)
    w.auto_numbered(1, "The till shall sell single visits and ten-visit cards.", requirement=True)
    w.auto_numbered(1, "The gate shall count people in the building.", requirement=True)
    w.auto_numbered(1, "The gate shall close when the building holds 300 people.", requirement=True)
    w.auto_numbered(0, "Water quality", heading=True)
    w.auto_numbered(1, "Chlorine readings shall be entered every two hours.", requirement=True)
    w.auto_numbered(1, "A reading out of range shall alert the duty manager.", requirement=True)
    w.auto_numbered(2, "The alert shall name the pool and the reading.", requirement=True)
    w.auto_numbered(2, "The alert shall repeat until it is acknowledged.", requirement=True)


def campsite_booking(w: Writer) -> None:
    w.heading("Campsite booking")
    w.heading("Arrival", level=2)
    w.para("Guests arrive between noon and eight in the evening.")
    w.inline("CS-1", "The desk shall record each arrival time (CS-1).")
    w.inline("CS-2", "Under rule CS-2, a late arrival keeps the pitch until ten the next morning.")
    w.para("The payment rules below build on CS-1.")
    w.heading("Payment", level=2)
    w.inline("CS-3", "A deposit of one night is taken when booking [CS-3].")
    w.inline("CS-4", "Requirement CS-4 states that the balance is paid on arrival.")
    w.inline("CS-5", "The deposit is returned if the site closes for flooding (CS-5).")


def theatre_box_office(w: Writer) -> None:
    w.heading("Theatre box office")
    w.heading("Sales", level=2)
    w.table(
        ["ID", "Requirement"],
        [
            ("TB-1", "Season ticket holders book a week early."),
            ("TB-2", "Group discounts start at ten seats."),
            ("TB-3", "Held seats are released 30 minutes before curtain."),
        ],
        read=(0, 1),
    )
    w.heading("Exceptions", level=2)
    w.requirement_heading(
        "TB-4",
        "TB-4 Cancelled performance",
        "Cancelled performance",
        ["All buyers are offered another date or their money back."],
        level=3,
    )
    w.requirement_heading(
        "TB-5", "TB-5 Lost ticket", "Lost ticket", ["A lost ticket is reprinted after an identity check."], level=3
    )


def spare_parts(w: Writer) -> None:
    w.heading("Spare parts catalogue")
    w.table(
        ["Part number", "Description", "Price"],
        [
            ("PN-1001", "Hex bolt M6 x 30", "0.12"),
            ("PN-1002", "Washer M6", "0.03"),
            ("PN-1003", "Drive belt 540 mm", "8.50"),
            ("PN-1004", "Bearing 608", "1.95"),
        ],
    )
    w.table(["Supplier", "Code", "Lead time"], [("Northline", "NL-20", "5 days"), ("Brask", "BK-7", "2 weeks")])


def committee_minutes(w: Writer) -> None:
    w.heading("Committee minutes")
    w.para("Present: five members. The accounts were approved.")
    w.heading("Actions", level=2)
    w.table(
        ["Ref", "Action", "Who", "By"],
        [
            ("AI-01", "Get two quotes for the roof", "M. Sato", "April"),
            ("AI-02", "Renew the insurance", "J. Ruiz", "March"),
            ("AI-03", "Book the hall for the annual meeting", "M. Sato", "May"),
        ],
    )


def release_test_report(w: Writer) -> None:
    w.heading("Test report, release 4")
    w.table(
        ["Test case", "Covers", "Result"],
        [
            ("TC-01", "CS-1", "Passed"),
            ("TC-02", "CS-2", "Failed"),
            ("TC-03", "CS-3", "Passed"),
        ],
    )
    w.heading("Environment", level=2)
    w.table(["Setting", "Value"], [("Build", "4.0.2"), ("Browser", "Firefox 140"), ("Tester", LEFT)])


SPECS = [
    Spec("mixed_folder/lending/Library lending rules.docx", "id-first", library_lending),
    Spec("mixed_folder/parking/Parking permits.docx", "id-first", parking_permits),
    Spec("mixed_folder/ferry/Ferry booking.docx", "id-later", ferry_booking),
    Spec("mixed_folder/greenhouse/Greenhouse control.docx", "headings", greenhouse_control),
    Spec("mixed_folder/clinic/Appointment reminders.docx", "table-per-requirement", appointment_reminders),
    Spec("mixed_folder/warehouse/Warehouse picking.docx", "lists", warehouse_picking),
    Spec("mixed_folder/warehouse/Release log.docx", "no-requirements", release_log),
    Spec("mixed_folder/bakery/Bestellannahme.docx", "number-column", order_intake_german, language="de"),
    Spec("Museum ticketing.docx", "id-later", museum_ticketing),
    Spec("Bike share stations.docx", "headings", bike_share),
    Spec("図書予約.docx", "id-first", book_reservations_japanese, language="ja"),
    Spec("Canteen menus.docx", "no-header", canteen_menus),
    Spec("Choir membership.docx", "merged-cells", choir_membership),
    Spec("Allotment gardens.docx", "empty-cells", allotment_gardens),
    Spec("Cinema kiosk.docx", "several-prefixes", cinema_kiosk),
    Spec("Recycling centre.docx", "numbered-paragraphs", recycling_centre),
    Spec("Swimming pool operations.docx", "numbered-paragraphs", swimming_pool),
    Spec("Campsite booking.docx", "inline-ids", campsite_booking),
    Spec("Theatre box office.docx", "two-layouts", theatre_box_office),
    Spec("Spare parts catalogue.docx", "no-requirements", spare_parts),
    Spec("Committee minutes.docx", "no-requirements", committee_minutes),
    Spec("Test report.docx", "no-requirements", release_test_report),
]
