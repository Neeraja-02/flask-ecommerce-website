import os
import sqlite3
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timezone, timedelta
from flask import Flask, render_template, request, flash, redirect, url_for, session, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = 'super_secret_anti_gravity_ecommerce_key'
DATABASE = 'database.db'

def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT DEFAULT 'customer',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                icon TEXT
            );

            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vendor_id INTEGER NOT NULL,
                category_id INTEGER,
                title TEXT NOT NULL,
                description TEXT,
                price REAL NOT NULL,
                stock INTEGER DEFAULT 0,
                image_url TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (vendor_id) REFERENCES users (id),
                FOREIGN KEY (category_id) REFERENCES categories (id)
            );

            CREATE TABLE IF NOT EXISTS cart (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                quantity INTEGER DEFAULT 1,
                FOREIGN KEY (user_id) REFERENCES users (id),
                FOREIGN KEY (product_id) REFERENCES products (id)
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                total_amount REAL NOT NULL,
                status TEXT DEFAULT 'Pending',
                payment_method TEXT,
                address TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id)
            );
            
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_title TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                FOREIGN KEY (order_id) REFERENCES orders (id)
            );
            
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT,
                business_inquiry TEXT,
                message TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        ''')
        db.commit()

@app.before_request
def load_logged_in_user():
    # Ensure tables exist without requiring a manual restart
    db = get_db()
    db.execute('''
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            product_title TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            price REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders (id)
        );
    ''')
    db.commit()

    user_id = session.get('user_id')
    if user_id is None:
        g.user = None
        g.cart_count = 0
    else:
        g.user = get_db().execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        if g.user:
            cart_res = get_db().execute('SELECT SUM(quantity) as count FROM cart WHERE user_id = ?', (user_id,)).fetchone()
            g.cart_count = cart_res['count'] if cart_res['count'] else 0
        else:
            g.cart_count = 0

# ================= AUTHENTICATION ================= #
@app.route('/register', methods=('GET', 'POST'))
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        role = request.form.get('role', 'customer')
        
        db = get_db()
        error = None
        
        if not username or not email or not password:
            error = 'All fields are required.'
        elif db.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone() is not None:
            error = 'User with this email is already registered.'
            
        if error is None:
            db.execute(
                'INSERT INTO users (username, email, password_hash, role) VALUES (?, ?, ?, ?)',
                (username, email, generate_password_hash(password), role)
            )
            db.commit()
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('login'))
            
        flash(error, 'danger')
    return render_template('register.html')

@app.route('/login', methods=('GET', 'POST'))
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        db = get_db()
        error = None
        user = db.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        
        if user is None or not check_password_hash(user['password_hash'], password):
            error = 'Invalid email or password.'
            
        if error is None:
            session.clear()
            session['user_id'] = user['id']
            session['role'] = user['role']
            flash('Logged in successfully!', 'success')
            if user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            elif user['role'] == 'vendor':
                return redirect(url_for('vendor_dashboard'))
            else:
                return redirect(url_for('index'))
                
        flash(error, 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

# ================= PUBLIC ROUTES ================= #
@app.route('/')
def index():
    db = get_db()
    products = db.execute('SELECT * FROM products ORDER BY created_at DESC LIMIT 8').fetchall()
    categories = db.execute('SELECT * FROM categories').fetchall()
    return render_template('index.html', products=products, categories=categories)


@app.route('/product/<int:id>')
def product_detail(id):
    product = get_db().execute('SELECT * FROM products WHERE id = ?', (id,)).fetchone()
    if product is None:
        flash('Product not found.', 'danger')
        return redirect(url_for('index'))
    return render_template('product.html', product=product)

# ================= CUSTOMER ROUTES ================= #
@app.route('/cart')
def cart():
    if not g.user:
        flash('Please log in to view your cart.', 'warning')
        return redirect(url_for('login'))
        
    db = get_db()
    cart_items = db.execute('''
        SELECT c.id, c.quantity, p.title, p.price, p.image_url, p.id as product_id
        FROM cart c JOIN products p ON c.product_id = p.id
        WHERE c.user_id = ?
    ''', (g.user['id'],)).fetchall()
    
    total = sum([item['price'] * item['quantity'] for item in cart_items])
    return render_template('cart.html', cart_items=cart_items, total=total)

@app.route('/cart/add/<int:product_id>', methods=['POST'])
def add_to_cart(product_id):
    if not g.user:
        flash('Please log in to add items to your cart.', 'warning')
        return redirect(url_for('login'))
        
    quantity = int(request.form.get('quantity', 1))
    if quantity < 1:
        quantity = 1
        
    db = get_db()
    existing_item = db.execute('SELECT * FROM cart WHERE user_id = ? AND product_id = ?', 
                               (g.user['id'], product_id)).fetchone()
                               
    if existing_item:
        db.execute('UPDATE cart SET quantity = quantity + ? WHERE id = ?', (quantity, existing_item['id']))
    else:
        db.execute('INSERT INTO cart (user_id, product_id, quantity) VALUES (?, ?, ?)',
                   (g.user['id'], product_id, quantity))
    db.commit()
    flash('Item added to cart!', 'success')
    return redirect(url_for('cart'))

@app.route('/cart/update/<int:cart_id>', methods=['POST'])
def update_cart(cart_id):
    if not g.user:
        return redirect(url_for('login'))
        
    quantity = int(request.form.get('quantity', 1))
    db = get_db()
    if quantity < 1:
        db.execute('DELETE FROM cart WHERE id = ? AND user_id = ?', (cart_id, g.user['id']))
    else:
        db.execute('UPDATE cart SET quantity = ? WHERE id = ? AND user_id = ?', (quantity, cart_id, g.user['id']))
    db.commit()
    return redirect(url_for('cart'))

@app.route('/cart/remove/<int:cart_id>')
def remove_from_cart(cart_id):
    if not g.user:
        return redirect(url_for('login'))
    db = get_db()
    db.execute('DELETE FROM cart WHERE id = ? AND user_id = ?', (cart_id, g.user['id']))
    db.commit()
    return redirect(url_for('cart'))

@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    if not g.user:
        return redirect(url_for('login'))
        
    db = get_db()
    cart_items = db.execute('''
        SELECT c.id, c.quantity, p.price, p.id as product_id, p.title as product_title
        FROM cart c JOIN products p ON c.product_id = p.id
        WHERE c.user_id = ?
    ''', (g.user['id'],)).fetchall()
    
    if not cart_items:
        flash('Your cart is empty.', 'warning')
        return redirect(url_for('index'))
        
    total = sum([item['price'] * item['quantity'] for item in cart_items])
    
    if request.method == 'POST':
        address = request.form['address']
        payment_method = request.form['payment_method']
        
        ist_offset = timedelta(hours=5, minutes=30)
        tz_ist = timezone(ist_offset)
        local_time = datetime.now(tz_ist).strftime("%Y-%m-%d %I:%M %p")
        
        cursor = db.execute('INSERT INTO orders (user_id, total_amount, payment_method, address, created_at) VALUES (?, ?, ?, ?, ?)',
                   (g.user['id'], total, payment_method, address, local_time))
        order_id = cursor.lastrowid
        
        for item in cart_items:
            db.execute('INSERT INTO order_items (order_id, product_id, product_title, quantity, price) VALUES (?, ?, ?, ?, ?)',
                       (order_id, item['product_id'], item['product_title'], item['quantity'], item['price']))
                       
        db.execute('DELETE FROM cart WHERE user_id = ?', (g.user['id'],))
        db.commit()
        
        flash('Order placed successfully!', 'success')
        return redirect(url_for('index'))
        
    return render_template('checkout.html', total=total)

@app.route('/profile')
def profile():
    if not g.user:
        flash('Please log in to view your profile.', 'warning')
        return redirect(url_for('login'))
    return render_template('profile.html', user=g.user)

@app.route('/orders')
def orders():
    if not g.user:
        flash('Please log in to view your orders.', 'warning')
        return redirect(url_for('login'))
    db = get_db()
    user_orders = db.execute('SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC', (g.user['id'],)).fetchall()
    
    orders_with_items = []
    for order in user_orders:
        order_dict = dict(order)
        items = db.execute('SELECT * FROM order_items WHERE order_id = ?', (order['id'],)).fetchall()
        order_dict['order_items'] = items
        orders_with_items.append(order_dict)
        
    return render_template('orders.html', orders=orders_with_items)

# ================= VENDOR ROUTES ================= #
@app.route('/vendor')
def vendor_dashboard():
    if not g.user or g.user['role'] != 'vendor':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
        
    db = get_db()
    products = db.execute('SELECT * FROM products WHERE vendor_id = ?', (g.user['id'],)).fetchall()
    
    sales_query = db.execute('''
        SELECT SUM(oi.price * oi.quantity) as total_sales
        FROM order_items oi
        JOIN products p ON oi.product_id = p.id
        WHERE p.vendor_id = ?
    ''', (g.user['id'],)).fetchone()
    total_sales = sales_query['total_sales'] if sales_query['total_sales'] else 0.0
    
    pending_query = db.execute('''
        SELECT COUNT(DISTINCT o.id) as pending_count
        FROM orders o
        JOIN order_items oi ON o.id = oi.order_id
        JOIN products p ON oi.product_id = p.id
        WHERE p.vendor_id = ? AND o.status = 'Pending'
    ''', (g.user['id'],)).fetchone()
    pending_orders = pending_query['pending_count'] if pending_query['pending_count'] else 0
    
    return render_template('vendor.html', products=products, total_sales=total_sales, pending_orders=pending_orders)

@app.route('/vendor/product/add', methods=['POST'])
def add_product():
    if not g.user or g.user['role'] != 'vendor':
        return redirect(url_for('index'))
        
    title = request.form['title']
    description = request.form['description']
    price = request.form['price']
    image_url = request.form.get('image_url', 'https://via.placeholder.com/400x300')
    
    db = get_db()
    db.execute('INSERT INTO products (vendor_id, title, description, price, image_url) VALUES (?, ?, ?, ?, ?)',
               (g.user['id'], title, description, price, image_url))
    db.commit()
    flash('Product added successfully!', 'success')
    return redirect(url_for('vendor_dashboard'))

@app.route('/vendor/product/edit/<int:product_id>', methods=['POST'])
def edit_product(product_id):
    if not g.user or g.user['role'] != 'vendor':
        return redirect(url_for('index'))
        
    title = request.form['title']
    description = request.form['description']
    price = request.form['price']
    image_url = request.form.get('image_url', '')
    
    db = get_db()
    # Check if product belongs to vendor
    product = db.execute('SELECT id FROM products WHERE id = ? AND vendor_id = ?', (product_id, g.user['id'])).fetchone()
    if product:
        db.execute('UPDATE products SET title = ?, description = ?, price = ?, image_url = ? WHERE id = ?',
                   (title, description, price, image_url, product_id))
        db.commit()
        flash('Product updated successfully!', 'success')
    else:
        flash('Unauthorized or product not found.', 'danger')
        
    return redirect(url_for('vendor_dashboard'))

@app.route('/vendor/product/delete/<int:product_id>', methods=['POST'])
def delete_product(product_id):
    if not g.user or g.user['role'] != 'vendor':
        return redirect(url_for('index'))
        
    db = get_db()
    # Check if product belongs to vendor
    product = db.execute('SELECT id FROM products WHERE id = ? AND vendor_id = ?', (product_id, g.user['id'])).fetchone()
    if product:
        db.execute('DELETE FROM products WHERE id = ?', (product_id,))
        db.commit()
        flash('Product deleted successfully!', 'success')
    else:
        flash('Unauthorized or product not found.', 'danger')
        
    return redirect(url_for('vendor_dashboard'))

# ================= ADMIN ROUTES ================= #
@app.route('/admin')
def admin_dashboard():
    if not g.user or g.user['role'] != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
        
    db = get_db()
    users = db.execute('SELECT * FROM users').fetchall()
    products = db.execute('SELECT * FROM products').fetchall()
    orders = db.execute('SELECT * FROM orders').fetchall()
    
    return render_template('admin.html', users=users, products=products, orders=orders)

@app.route('/contact', methods=['POST'])
def contact():
    name = request.form['name']
    email = request.form['email']
    message = request.form['message']
    db = get_db()
    db.execute('INSERT INTO contacts (name, email, message) VALUES (?, ?, ?)', (name, email, message))
    db.commit()
    
    # Try sending an automated confirmation email
    try:
        sender_email = os.environ.get('MAIL_USERNAME', 'your_email@gmail.com')
        sender_password = os.environ.get('MAIL_PASSWORD', 'your_app_password')
        
        msg = MIMEMultipart()
        msg['From'] = f"GravEcom <{sender_email}>"
        msg['To'] = email
        msg['Subject'] = "Thank you for contacting GravEcom!"
        
        body = f"Hi {name},\n\nThank you for reaching out! We have received your message:\n\n\"{message}\"\n\nOur support team will review it and get back to you shortly.\n\nBest regards,\nGravEcom Team"
        msg.attach(MIMEText(body, 'plain'))
        
        # Using Gmail SMTP by default
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        # Note: If credentials are the default placeholders, this login will fail and jump to except
        server.login(sender_email, sender_password)
        server.sendmail(sender_email, email, msg.as_string())
        server.quit()
        
        flash('Message sent successfully! A confirmation email has been sent to you.', 'success')
    except Exception as e:
        print(f"Email could not be sent (requires valid SMTP credentials): {e}")
        flash('Message saved successfully! (Note: Auto-reply email requires SMTP setup)', 'success')
        
    return redirect(url_for('index'))

if __name__ == '__main__':
    init_db()
    app.run(debug=True)
