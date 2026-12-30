# Alh. MOHD ALI ENTERPRISES, Minna: bookkeeping

A Django bookkeeping system for a bakery ingredients dealer: sales, invoices and receipts, purchases and supplier balances, expenses, cash book, stock, customer statements, staff permissions, audit trail and reports.

It keeps records only. Nothing is ordered or paid for online, there is no public shop, and only staff can log in.

Built with Django 5.2 (long-term support), Django templates, Bootstrap 5, plain JavaScript and Chart.js. Needs Python 3.10 or newer; tested on 3.13. All front-end files are included, so nothing loads from another website.

## Run it on your computer

```bash
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                # Windows: copy .env.example .env
python manage.py migrate
python manage.py createsuperuser    # asks for email, first name and password
python manage.py load_sample_data   # optional: 20 items with PLACEHOLDER prices
python manage.py runserver
```

Open http://127.0.0.1:8000/ and log in.

To try it with pretend customers, sales, purchases and expenses, use `python manage.py load_sample_data --with-records` on an empty database. Never do that on your real books. To start again, delete `db.sqlite3` and run `migrate`.

**Before you start recording:** open Settings and fill in the business name, logo, phone, address, bank account, tax, and the **opening cash and bank balances**. Then check every price.

## Accounts

The account made with `createsuperuser` is the owner. It can do everything and cannot be changed by other staff. Add everyone else under Staff: pick a role, adjust the ticks, save, and send them the set-password link.

| Role | Usual permissions |
|---|---|
| Administrator | Everything |
| Manager | Everything except staff accounts and settings |
| Sales officer | Record sales, view customers and stock, record money received |
| Store keeper | View sales, stock, purchases, suppliers |
| Accountant | View sales, record and verify money received, expenses, supplier payments, cash book, reports |

Django's own `/admin/` site is left out on purpose. It would let someone change stock or payments without the checks and history below.

## Daily use

| To record | Go to |
|---|---|
| A counter or credit sale | Record sale |
| Money a customer pays later | Open the sale, then Record money received |
| Goods bought from a supplier | New > Purchase |
| Money paid to a supplier | Open the purchase, then Pay supplier |
| Rent, fuel, salaries | Expenses |
| What happened to the money | Cash book |
| Who owes whom | Reports > Receivables and Payables, or a customer's or supplier's Statement |

Sales, payments, purchases and expenses can be dated in the past, never in the future.

## Rules the system follows

**Stock.** Each pack size has its own stock. A draft takes nothing. Stock is taken once, when the sale is recorded. If any item is short, nothing changes. Voiding puts the stock back once, and a void sale cannot be brought back. This runs in a locked database transaction, and the database itself also refuses a second deduction for the same sale line.

**Editing.** Only drafts can be edited, so an invoice never changes after it is made. To correct a recorded sale, void it and record a new one. A purchase cannot be edited or deleted: correct the count with a stock adjustment.

**Prices.** The customer pays the lowest price they qualify for: retail (or wholesale, for a wholesale customer buying the minimum quantity), a special offer, a percentage off, or a price agreed with them. The customer's own discount and a bulk discount are not added together; the larger one counts. See `products/pricing.py`.

**Changing a price on a sale** needs the Override prices permission and a reason. It is kept in the item's price history and on the sale.

**Money received.** Cash counts at once. A transfer, POS or cheque entered by someone without Verify payments waits for approval.

**Cash book.** Opening balances, plus receipts, less refunds, expenses and supplier payments. Cash is one account; transfers, POS and cheques are the bank account. Moving money between cash and bank is not recorded.

**Sales and profit.** Reports count recorded sales that are not void, on their sale date. Profit = sales - tax - average purchase cost of the goods - expenses. Record goods you buy under Purchases, not Expenses.

## Tests

```bash
python manage.py test
```

The tests cover stock, sales, payments, invoices, pricing, the cash book, supplier payments, statements, staff permissions, reports, live-site settings, every staff page, and two people recording sales at the same moment.

## Where things are

```
config/      settings (base, development, production), main URLs, WSGI
core/        business settings, payment methods, uploads, activity log
accounts/    login, staff permissions
customers/   customer records
products/    categories, brands, items, pack sizes, pricing rules
inventory/   suppliers, purchases, supplier payments, stock movements
orders/      sales (stored as "orders") and the stock policy
payments/    money received and expenses
invoicing/   invoice numbers, printable pages, PDF
reports/     report figures, cash book, statements, CSV downloads
dashboard/   every staff page
templates/   includes/, dashboard/, invoicing/, registration/
static/      css/theme.css, js/, vendor/ (Bootstrap, icons, Chart.js, Archivo font)
```

See `DEPLOYMENT.md` for PythonAnywhere.

## Moving from the online-shop version

Run `python manage.py migrate` after backing up the database. Sales, receipts, purchases, expenses, stock and customers are kept. Delivery stages become "Recorded", and cash on delivery or at store becomes "Cash". **Removed for good:** testimonials, contact messages, product photos and descriptions, customer logins and saved addresses (each customer keeps their main address), and online-shop settings. Purchases made before the upgrade show as unpaid, because payments to suppliers were not recorded before; enter them on each purchase, dated when you paid.
"# alhalimaguwa" 
