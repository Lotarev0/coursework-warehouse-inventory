"""Информационная система учёта товаров и движения складских запасов.

Запуск python warehouse.py. База SQLite создаётся рядом с программой.
Количество хранится целым числом тысячных долей единицы.
"""
from pathlib import Path
from decimal import Decimal, InvalidOperation
from datetime import datetime
import os
import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox


def quantity(text):
    try:
        value = Decimal(str(text).strip().replace(',', '.'))
    except InvalidOperation:
        raise ValueError('Введите числовое количество.') from None
    if not value.is_finite() or value <= 0 or value > Decimal('999999999'):
        raise ValueError('Количество должно быть положительным и не больше 999999999.')
    scaled = value * 1000
    if scaled != scaled.to_integral_value():
        raise ValueError('Допускается не больше трёх знаков после запятой.')
    return int(scaled)


def formatted(value):
    return format(Decimal(value) / 1000, 'f').rstrip('0').rstrip('.') if value % 1000 else str(value // 1000)


class Warehouse:
    def __init__(self, filename):
        self.db = sqlite3.connect(filename, timeout=10)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY,
                sku TEXT NOT NULL UNIQUE CHECK(length(trim(sku)) > 0),
                name TEXT NOT NULL CHECK(length(trim(name)) > 0),
                unit TEXT NOT NULL CHECK(length(trim(unit)) > 0)
            );
            CREATE TABLE IF NOT EXISTS warehouses (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS balances (
                product_id INTEGER NOT NULL REFERENCES products(id),
                warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
                quantity INTEGER NOT NULL CHECK(quantity >= 0),
                PRIMARY KEY(product_id, warehouse_id)
            );
            CREATE TABLE IF NOT EXISTS movements (
                id INTEGER PRIMARY KEY,
                occurred_at TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('Приход','Расход','Перемещение')),
                product_id INTEGER NOT NULL REFERENCES products(id),
                source_id INTEGER REFERENCES warehouses(id),
                destination_id INTEGER REFERENCES warehouses(id),
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                note TEXT NOT NULL DEFAULT '',
                CHECK((kind='Приход' AND source_id IS NULL AND destination_id IS NOT NULL)
                    OR (kind='Расход' AND source_id IS NOT NULL AND destination_id IS NULL)
                    OR (kind='Перемещение' AND source_id IS NOT NULL AND destination_id IS NOT NULL AND source_id<>destination_id))
            );
            INSERT OR IGNORE INTO warehouses(id,name) VALUES (1,'Основной склад'),(2,'Резервный склад');
        ''')

    def products(self):
        return self.db.execute('SELECT id,sku,name,unit FROM products ORDER BY name,id').fetchall()

    def save_product(self, sku, name, unit, product_id=None):
        sku, name, unit = sku.strip(), name.strip(), unit.strip()
        if not sku or not name or not unit:
            raise ValueError('Заполните артикул, название и единицу измерения.')
        with self.db:
            if product_id is None:
                self.db.execute('INSERT INTO products(sku,name,unit) VALUES (?,?,?)', (sku,name,unit))
            else:
                old = self.db.execute('SELECT unit FROM products WHERE id=?', (product_id,)).fetchone()
                if old is None:
                    raise ValueError('Товар не найден.')
                if old[0] != unit and self.db.execute('SELECT 1 FROM movements WHERE product_id=? LIMIT 1', (product_id,)).fetchone():
                    raise ValueError('Единицу товара с движениями изменять нельзя.')
                self.db.execute('UPDATE products SET sku=?,name=?,unit=? WHERE id=?', (sku,name,unit,product_id))

    def balance(self, product, warehouse):
        row = self.db.execute('SELECT quantity FROM balances WHERE product_id=? AND warehouse_id=?', (product,warehouse)).fetchone()
        return row[0] if row else 0

    def post(self, kind, product, amount, source=None, destination=None, note=''):
        amount = quantity(amount)
        if kind not in ('Приход','Расход','Перемещение'):
            raise ValueError('Неизвестная операция.')
        if kind == 'Приход':
            source = None
        elif kind == 'Расход':
            destination = None
        if ((kind != 'Приход' and not source) or (kind != 'Расход' and not destination)
                or (kind == 'Перемещение' and source == destination)):
            raise ValueError('Выберите корректные склады. Для перемещения нужны разные склады.')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute('SELECT unit FROM products WHERE id=?', (product,)).fetchone()
            if row is None:
                raise ValueError('Выберите товар.')
            if row[0].lower() in ('шт', 'шт.') and amount % 1000:
                raise ValueError('Штучный товар учитывается целыми единицами.')
            if source is not None:
                updated = self.db.execute('''UPDATE balances SET quantity=quantity-?
                    WHERE product_id=? AND warehouse_id=? AND quantity>=?''', (amount,product,source,amount))
                if updated.rowcount != 1:
                    raise ValueError('На складе недостаточно товара.')
            if destination is not None:
                self.db.execute('''INSERT INTO balances(product_id,warehouse_id,quantity) VALUES (?,?,?)
                    ON CONFLICT(product_id,warehouse_id) DO UPDATE SET quantity=quantity+excluded.quantity''', (product,destination,amount))
            self.db.execute('''INSERT INTO movements(occurred_at,kind,product_id,source_id,destination_id,quantity,note)
                VALUES (?,?,?,?,?,?,?)''', (datetime.now().isoformat(sep=' ', timespec='seconds'),kind,product,source,destination,amount,note.strip()))

    def inventory(self):
        return self.db.execute('''SELECT p.sku,p.name,w.name,coalesce(b.quantity,0),p.unit
            FROM products p CROSS JOIN warehouses w
            LEFT JOIN balances b ON b.product_id=p.id AND b.warehouse_id=w.id
            ORDER BY p.name,w.id''').fetchall()

    def journal(self):
        return self.db.execute('''SELECT m.id,m.occurred_at,m.kind,p.sku,p.name,
            coalesce(s.name,'—'),coalesce(d.name,'—'),m.quantity,p.unit,m.note
            FROM movements m JOIN products p ON p.id=m.product_id
            LEFT JOIN warehouses s ON s.id=m.source_id
            LEFT JOIN warehouses d ON d.id=m.destination_id
            ORDER BY m.id DESC''').fetchall()

    def close(self):
        self.db.close()


class Application(tk.Tk):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.title('Учёт товаров и складских запасов')
        self.geometry('1150x650')
        self.minsize(850, 500)
        self.product_id = None
        tabs = ttk.Notebook(self)
        tabs.pack(fill='both', expand=True, padx=12, pady=12)
        self.tables = {}
        self.fields = {}
        for title, columns in [
            ('Товары', ('Артикул','Название','Ед. изм.')),
            ('Остатки', ('Артикул','Товар','Склад','Количество','Ед. изм.')),
            ('Движения', ('№','Дата','Операция','Артикул','Товар','Откуда','Куда','Количество','Ед. изм.','Основание'))]:
            frame = ttk.Frame(tabs)
            tabs.add(frame, text=title)
            tree = ttk.Treeview(frame, columns=columns, show='headings')
            for column in columns:
                tree.heading(column, text=column)
                tree.column(column, width=120 if column not in ('Товар','Название') else 220)
            scrollbar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
            horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
            tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
            tree.grid(row=0,column=0,sticky='nsew')
            scrollbar.grid(row=0,column=1,sticky='ns')
            horizontal.grid(row=1,column=0,sticky='ew')
            frame.rowconfigure(0,weight=1)
            frame.columnconfigure(0,weight=1)
            self.tables[title] = tree
            if title == 'Товары':
                form = ttk.Frame(frame,padding=8)
                form.grid(row=2,column=0,sticky='ew')
                for n,label in enumerate(columns):
                    ttk.Label(form,text=label).grid(row=0,column=n,sticky='w')
                    field = ttk.Entry(form,width=27)
                    field.grid(row=1,column=n,padx=(0,8))
                    self.fields[label] = field
                ttk.Button(form,text='Сохранить',command=self.save).grid(row=1,column=3,padx=5)
                ttk.Button(form,text='Новый товар',command=self.clear).grid(row=1,column=4)
                tree.bind('<<TreeviewSelect>>',self.select_product)
        bar = ttk.Frame(self,padding=(12,0,12,12))
        bar.pack(fill='x')
        for kind in ['Приход','Расход','Перемещение']:
            ttk.Button(bar,text=kind,command=lambda k=kind:self.operation(k)).pack(side='left',padx=(0,8))
        ttk.Button(bar,text='Обновить',command=self.refresh).pack(side='right')
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.refresh()

    def refresh(self):
        self.product_rows = self.store.products()
        data = {'Товары':[(r[0],r[1:]) for r in self.product_rows],
                'Остатки':[(i,(*r[:3],formatted(r[3]),r[4])) for i,r in enumerate(self.store.inventory())],
                'Движения':[(r[0],(*r[:7],formatted(r[7]),*r[8:])) for r in self.store.journal()]}
        for title, rows in data.items():
            tree = self.tables[title]
            tree.delete(*tree.get_children())
            for key, values in rows:
                tree.insert('', 'end', iid=str(key), values=values)

    def clear(self):
        self.product_id = None
        for field in self.fields.values():
            field.delete(0,tk.END)

    def select_product(self, event):
        selected = self.tables['Товары'].selection()
        if not selected:
            return
        self.clear()
        self.product_id = int(selected[0])
        values = self.tables['Товары'].item(selected[0],'values')
        for field,value in zip(self.fields.values(), values):
            field.insert(0,value)

    def save(self):
        try:
            self.store.save_product(*(f.get() for f in self.fields.values()), self.product_id)
        except (ValueError,sqlite3.IntegrityError) as error:
            messagebox.showerror('Товар', str(error), parent=self)
            return
        self.clear()
        self.refresh()

    def operation(self, kind):
        if not self.product_rows:
            messagebox.showinfo('Учёт','Сначала добавьте товар.',parent=self)
            return
        window = tk.Toplevel(self)
        window.title(kind)
        window.transient(self)
        window.grab_set()
        labels = ['Товар','Откуда','Куда','Количество','Основание']
        fields = []
        warehouse_values = [f'{r[0]} · {r[1]}' for r in self.store.db.execute('SELECT id,name FROM warehouses ORDER BY id')]
        values = [[f'{r[0]} · {r[1]} · {r[2]}' for r in self.product_rows],warehouse_values,warehouse_values]
        for i,label in enumerate(labels):
            ttk.Label(window,text=label).grid(row=i,column=0,padx=10,pady=7,sticky='w')
            field = ttk.Combobox(window,values=values[i],state='readonly',width=45) if i<3 else ttk.Entry(window,width=48)
            field.grid(row=i,column=1,padx=10,pady=7)
            if i<3:
                field.current(1 if i==2 and len(values[i])>1 else 0)
            fields.append(field)
        if kind=='Приход':
            fields[1].configure(state='disabled')
        if kind=='Расход':
            fields[2].configure(state='disabled')

        def post():
            try:
                self.store.post(kind,int(fields[0].get().partition(' · ')[0]), fields[3].get(),
                                source=int(fields[1].get().partition(' · ')[0]),
                                destination=int(fields[2].get().partition(' · ')[0]),note=fields[4].get())
            except (ValueError,sqlite3.IntegrityError,sqlite3.OperationalError) as error:
                messagebox.showerror(kind,str(error),parent=window)
                return
            window.destroy()
            self.refresh()
        ttk.Button(window,text='Провести',command=post).grid(row=5,column=1,padx=10,pady=12,sticky='e')
        fields[3].focus_set()

    def close(self):
        self.store.close()
        self.destroy()


if __name__ == '__main__':
    database = os.environ.get('WAREHOUSE_DB',str(Path(__file__).with_suffix('.sqlite3')))
    Application(Warehouse(database)).mainloop()
