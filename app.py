from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
import os
from datetime import datetime
from decimal import Decimal

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-here-change-in-production'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# Models
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Account(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    account_code = db.Column(db.String(20), unique=True, nullable=False)
    account_name = db.Column(db.String(200), nullable=False)
    account_type = db.Column(db.String(50), nullable=False)
    category = db.Column(db.String(100), nullable=False)
    normal_balance = db.Column(db.String(10), nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class Transaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    description = db.Column(db.String(500), nullable=False)
    account_debit = db.Column(db.String(20), nullable=False)
    account_credit = db.Column(db.String(20), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    reference = db.Column(db.String(100))
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    user = db.relationship('User', backref=db.backref('transactions', lazy=True))

class JournalEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    description = db.Column(db.String(500), nullable=False)
    account_code = db.Column(db.String(20), nullable=False)
    account_name = db.Column(db.String(200), nullable=False)
    debit = db.Column(db.Float, default=0)
    credit = db.Column(db.Float, default=0)
    reference = db.Column(db.String(100))
    transaction_id = db.Column(db.Integer, db.ForeignKey('transaction.id'))
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Field baru untuk ledger tracking
    ledger_processed = db.Column(db.Boolean, default=True)  # Auto-process ke ledger
    ledger_date = db.Column(db.DateTime, default=datetime.utcnow)
    
    transaction = db.relationship('Transaction', backref=db.backref('journal_entries', lazy=True))
    user = db.relationship('User', backref=db.backref('journal_entries', lazy=True))

class AdjustingEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    reference = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(500), nullable=False)
    account_debit_code = db.Column(db.String(20), nullable=False)
    account_debit_name = db.Column(db.String(200), nullable=False)
    account_credit_code = db.Column(db.String(20), nullable=False)
    account_credit_name = db.Column(db.String(200), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    adjustment_type = db.Column(db.String(100))
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    user = db.relationship('User', backref=db.backref('adjusting_entries', lazy=True))

class ClosingEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    reference = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(500), nullable=False)
    account_debit_code = db.Column(db.String(20), nullable=False)
    account_debit_name = db.Column(db.String(200), nullable=False)
    account_credit_code = db.Column(db.String(20), nullable=False)
    account_credit_name = db.Column(db.String(200), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    entry_type = db.Column(db.String(100))
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    user = db.relationship('User', backref=db.backref('closing_entries', lazy=True))

# CLASS UNTUK LEDGER PROCESSING
class LedgerProcessor:
    def __init__(self, user_id):
        self.user_id = user_id
    
    def get_ledger_entries(self, account_code=None, start_date=None, end_date=None):
        """Get ledger entries with running balance"""
        query = JournalEntry.query.filter_by(
            created_by=self.user_id,
            ledger_processed=True
        )
        
        if account_code:
            query = query.filter_by(account_code=account_code)
        
        if start_date:
            query = query.filter(JournalEntry.date >= start_date)
        
        if end_date:
            query = query.filter(JournalEntry.date <= end_date)
        
        entries = query.order_by(JournalEntry.date, JournalEntry.id).all()
        
        # Calculate running balance
        running_balance = 0
        ledger_data = []
        
        for entry in entries:
            account = Account.query.filter_by(account_code=entry.account_code).first()
            
            if account and account.normal_balance == 'Debit':
                running_balance += entry.debit - entry.credit
            else:
                running_balance += entry.credit - entry.debit
            
            ledger_data.append({
                'entry': entry,
                'running_balance': running_balance
            })
        
        return ledger_data

    def get_account_balance(self, account_code):
        """Get current balance for specific account"""
        entries = self.get_ledger_entries(account_code)
        if entries:
            return entries[-1]['running_balance']
        return 0

# CLASS BARU UNTUK LEDGER
class Ledger:
    def __init__(self, account, entries):
        self.account = account
        self.entries = entries
        self.total_debit = sum(entry.debit for entry in entries)
        self.total_credit = sum(entry.credit for entry in entries)
        
        # Calculate running balance
        self.running_balance = 0
        self.balance_history = []
        
        for entry in entries:
            if self.account.normal_balance == 'Debit':
                self.running_balance += entry.debit - entry.credit
            else:
                self.running_balance += entry.credit - entry.debit
            self.balance_history.append({
                'entry': entry,
                'balance': self.running_balance
            })
    
    def get_final_balance(self):
        return self.running_balance

# CLASS BARU UNTUK TRIAL BALANCE
class TrialBalance:
    def __init__(self, period=None):
        self.period = period or datetime.now().strftime('%B %Y')
        self.accounts_data = []
        self.total_debit = 0
        self.total_credit = 0
        
    def add_account_balance(self, account, debit, credit):
        self.accounts_data.append({
            'account': account,
            'debit': debit,
            'credit': credit
        })
        self.total_debit += debit
        self.total_credit += credit
    
    def is_balanced(self):
        return abs(self.total_debit - self.total_credit) < 0.01
    
    def get_difference(self):
        return abs(self.total_debit - self.total_credit)
    
    def get_accounts_by_type(self, account_type):
        return [item for item in self.accounts_data if item['account'].account_type == account_type]
    
    def get_summary_by_type(self):
        summary = {}
        for item in self.accounts_data:
            acc_type = item['account'].account_type
            if acc_type not in summary:
                summary[acc_type] = {'debit': 0, 'credit': 0, 'count': 0}
            summary[acc_type]['debit'] += item['debit']
            summary[acc_type]['credit'] += item['credit']
            summary[acc_type]['count'] += 1
        return summary

# CLASS BARU UNTUK FINANCIAL STATEMENT
class FinancialStatement:
    def __init__(self, period=None):
        self.period = period or datetime.now().strftime('%B %Y')
        self.income_statement = {}
        self.balance_sheet = {}
        
    def calculate_income_statement(self, trial_balance):
        # Pendapatan
        revenue_accounts = trial_balance.get_accounts_by_type('Pendapatan')
        total_revenue = sum(item['credit'] - item['debit'] for item in revenue_accounts)
        
        # Beban
        expense_accounts = trial_balance.get_accounts_by_type('Beban')
        total_expenses = sum(item['debit'] - item['credit'] for item in expense_accounts)
        
        net_income = total_revenue - total_expenses
        
        self.income_statement = {
            'revenue': total_revenue,
            'expenses': total_expenses,
            'net_income': net_income
        }
        
        return self.income_statement
    
    def calculate_balance_sheet(self, trial_balance):
        # Aset
        asset_accounts = trial_balance.get_accounts_by_type('Aset')
        total_assets = sum(item['debit'] - item['credit'] for item in asset_accounts)
        
        # Kewajiban
        liability_accounts = trial_balance.get_accounts_by_type('Kewajiban')
        total_liabilities = sum(item['credit'] - item['debit'] for item in liability_accounts)
        
        # Ekuitas
        equity_accounts = trial_balance.get_accounts_by_type('Ekuitas')
        total_equity = sum(item['credit'] - item['debit'] for item in equity_accounts)
        
        # Add net income to equity
        net_income = self.income_statement.get('net_income', 0)
        total_equity += net_income
        
        self.balance_sheet = {
            'assets': total_assets,
            'liabilities': total_liabilities,
            'equity': total_equity
        }
        
        return self.balance_sheet
    
    def get_financial_ratios(self):
        """Calculate basic financial ratios"""
        ratios = {}
        
        # Profitability ratios
        if self.income_statement['revenue'] > 0:
            ratios['net_margin'] = (self.income_statement['net_income'] / self.income_statement['revenue']) * 100
        
        # Liquidity ratios (simplified)
        if self.balance_sheet['liabilities'] > 0:
            ratios['current_ratio'] = self.balance_sheet['assets'] / self.balance_sheet['liabilities']
        
        # Solvency ratios
        if self.balance_sheet['assets'] > 0:
            ratios['debt_ratio'] = self.balance_sheet['liabilities'] / self.balance_sheet['assets']
        
        if self.balance_sheet['equity'] > 0:
            ratios['debt_to_equity'] = self.balance_sheet['liabilities'] / self.balance_sheet['equity']
        
        return ratios
    
    def calculate_cash_flow(self, trial_balance):
        """Calculate simplified cash flow"""
        # This is a simplified version - in real app, you'd need more detailed tracking
        cash_accounts = trial_balance.get_accounts_by_type('Aset')
        cash_balance = 0
        
        for item in cash_accounts:
            if 'Kas' in item['account'].account_name or 'Bank' in item['account'].account_name:
                cash_balance += item['debit'] - item['credit']
        
        return {
            'operating_activities': self.income_statement['net_income'],
            'investing_activities': 0,  # Simplified
            'financing_activities': 0,  # Simplified
            'net_cash_flow': self.income_statement['net_income'],
            'cash_balance': cash_balance
        }

class ClosingProcessor:
    def __init__(self, user_id, period=None):
        self.user_id = user_id
        self.period = period or datetime.now().strftime('%B %Y')
        self.closing_entries = []
        self.income_summary = 0
        self.revenue_total = 0
        self.expense_total = 0
        
    def calculate_totals(self, trial_balance):
        """Calculate revenue and expense totals for closing"""
        # Revenue accounts (normal balance: Credit)
        revenue_accounts = trial_balance.get_accounts_by_type('Pendapatan')
        self.revenue_total = sum(item['credit'] - item['debit'] for item in revenue_accounts)
        
        # Expense accounts (normal balance: Debit)
        expense_accounts = trial_balance.get_accounts_by_type('Beban')
        self.expense_total = sum(item['debit'] - item['credit'] for item in expense_accounts)
        
        # Net income/loss
        self.income_summary = self.revenue_total - self.expense_total
        
        return {
            'revenue_total': self.revenue_total,
            'expense_total': self.expense_total,
            'net_income': self.income_summary
        }
    
    def generate_closing_entries(self, trial_balance):
        """Generate the four standard closing entries"""
        self.calculate_totals(trial_balance)
        self.closing_entries = []
        
        # 1. Close Revenue accounts to Income Summary
        revenue_accounts = trial_balance.get_accounts_by_type('Pendapatan')
        for item in revenue_accounts:
            revenue_amount = item['credit'] - item['debit']
            if revenue_amount > 0:
                entry = {
                    'type': 'CLOSE_REVENUE',
                    'reference': f"CLS-REV-{item['account'].account_code}",
                    'description': f"Penutupan akun pendapatan {item['account'].account_name}",
                    'account_debit_code': item['account'].account_code,
                    'account_debit_name': item['account'].account_name,
                    'account_credit_code': '3201',  # Income Summary account
                    'account_credit_name': 'Ikhtisar Laba Rugi',
                    'amount': revenue_amount,
                    'entry_type': 'Pendapatan'
                }
                self.closing_entries.append(entry)
        
        # 2. Close Expense accounts to Income Summary
        expense_accounts = trial_balance.get_accounts_by_type('Beban')
        for item in expense_accounts:
            expense_amount = item['debit'] - item['credit']
            if expense_amount > 0:
                entry = {
                    'type': 'CLOSE_EXPENSE',
                    'reference': f"CLS-EXP-{item['account'].account_code}",
                    'description': f"Penutupan akun beban {item['account'].account_name}",
                    'account_debit_code': '3201',  # Income Summary account
                    'account_debit_name': 'Ikhtisar Laba Rugi',
                    'account_credit_code': item['account'].account_code,
                    'account_credit_name': item['account'].account_name,
                    'amount': expense_amount,
                    'entry_type': 'Beban'
                }
                self.closing_entries.append(entry)
        
        # 3. Close Income Summary to Capital
        if self.income_summary != 0:
            if self.income_summary > 0:  # Net Income
                entry = {
                    'type': 'CLOSE_INCOME_SUMMARY',
                    'reference': 'CLS-INCOME',
                    'description': 'Penutupan Ikhtisar Laba Rugi (Laba) ke Modal',
                    'account_debit_code': '3201',  # Income Summary
                    'account_debit_name': 'Ikhtisar Laba Rugi',
                    'account_credit_code': '3101',  # Capital account
                    'account_credit_name': 'Modal Disetor',
                    'amount': self.income_summary,
                    'entry_type': 'Laba Bersih'
                }
            else:  # Net Loss
                entry = {
                    'type': 'CLOSE_INCOME_SUMMARY',
                    'reference': 'CLS-LOSS',
                    'description': 'Penutupan Ikhtisar Laba Rugi (Rugi) ke Modal',
                    'account_debit_code': '3101',  # Capital account
                    'account_debit_name': 'Modal Disetor',
                    'account_credit_code': '3201',  # Income Summary
                    'account_credit_name': 'Ikhtisar Laba Rugi',
                    'amount': abs(self.income_summary),
                    'entry_type': 'Rugi Bersih'
                }
            self.closing_entries.append(entry)
        
        # 4. Close Drawing/Prive accounts to Capital
        drawing_accounts = [item for item in trial_balance.accounts_data 
                          if 'Prive' in item['account'].account_name or 
                             item['account'].normal_balance == 'Debit']
        
        for item in drawing_accounts:
            drawing_amount = item['debit'] - item['credit']
            if drawing_amount > 0:
                entry = {
                    'type': 'CLOSE_DRAWING',
                    'reference': f"CLS-DRW-{item['account'].account_code}",
                    'description': f"Penutupan akun prive {item['account'].account_name}",
                    'account_debit_code': '3101',  # Capital account
                    'account_debit_name': 'Modal Disetor',
                    'account_credit_code': item['account'].account_code,
                    'account_credit_name': item['account'].account_name,
                    'amount': drawing_amount,
                    'entry_type': 'Prive'
                }
                self.closing_entries.append(entry)
        
        return self.closing_entries
    
    def validate_closing_entries(self):
        """Validate that closing entries are balanced"""
        total_debit = sum(entry['amount'] for entry in self.closing_entries 
                         if entry['type'] in ['CLOSE_EXPENSE', 'CLOSE_INCOME_SUMMARY', 'CLOSE_DRAWING'])
        total_credit = sum(entry['amount'] for entry in self.closing_entries 
                          if entry['type'] in ['CLOSE_REVENUE', 'CLOSE_INCOME_SUMMARY', 'CLOSE_DRAWING'])
        
        # Adjust for net loss scenario
        net_loss_entries = [entry for entry in self.closing_entries 
                           if entry['type'] == 'CLOSE_INCOME_SUMMARY' and self.income_summary < 0]
        if net_loss_entries:
            total_debit += net_loss_entries[0]['amount']
            total_credit -= net_loss_entries[0]['amount']
        
        return abs(total_debit - total_credit) < 0.01

# CLASS BARU UNTUK POST-CLOSING TRIAL BALANCE
class PostClosingTrialBalance:
    def __init__(self, period=None):
        self.period = period or datetime.now().strftime('%B %Y')
        self.real_accounts_data = []  # Only Asset, Liability, Equity accounts
        self.total_debit = 0
        self.total_credit = 0
        self.closing_entries_count = 0
        self.next_period = self._calculate_next_period()
        
    def _calculate_next_period(self):
        """Calculate the next accounting period"""
        current_date = datetime.now()
        next_month = current_date.month % 12 + 1
        next_year = current_date.year + (1 if next_month == 1 else 0)
        next_period_date = current_date.replace(year=next_year, month=next_month)
        return next_period_date.strftime('%B %Y')
    
    def add_real_account_balance(self, account, debit, credit):
        """Add only real accounts (Assets, Liabilities, Equity)"""
        if account.account_type in ['Aset', 'Kewajiban', 'Ekuitas']:
            self.real_accounts_data.append({
                'account': account,
                'debit': debit,
                'credit': credit
            })
            self.total_debit += debit
            self.total_credit += credit
    
    def is_balanced(self):
        """Check if post-closing trial balance is balanced"""
        return abs(self.total_debit - self.total_credit) < 0.01
    
    def get_difference(self):
        """Get the difference between total debit and credit"""
        return abs(self.total_debit - self.total_credit)
    
    def get_accounts_by_type(self, account_type):
        """Get accounts by type (only real accounts)"""
        return [item for item in self.real_accounts_data if item['account'].account_type == account_type]
    
    def get_summary(self):
        """Get summary of post-closing trial balance"""
        summary = {
            'total_real_accounts': len(self.real_accounts_data),
            'asset_accounts': len(self.get_accounts_by_type('Aset')),
            'liability_accounts': len(self.get_accounts_by_type('Kewajiban')),
            'equity_accounts': len(self.get_accounts_by_type('Ekuitas')),
            'total_debit': self.total_debit,
            'total_credit': self.total_credit,
            'is_balanced': self.is_balanced(),
            'difference': self.get_difference()
        }
        return summary
    
    def validate_for_new_period(self):
        """Validate that the post-closing trial balance is ready for new period"""
        validation = {
            'is_valid': True,
            'issues': []
        }
        
        # Check if balanced
        if not self.is_balanced():
            validation['is_valid'] = False
            validation['issues'].append('Trial balance tidak seimbang')
        
        # Check if only real accounts exist
        nominal_accounts = [item for item in self.real_accounts_data 
                          if item['account'].account_type in ['Pendapatan', 'Beban']]
        if nominal_accounts:
            validation['is_valid'] = False
            validation['issues'].append('Masih terdapat akun nominal yang belum ditutup')
        
        # Check if equity account reflects net income
        equity_accounts = self.get_accounts_by_type('Ekuitas')
        if not equity_accounts:
            validation['is_valid'] = False
            validation['issues'].append('Tidak ada akun ekuitas')
        
        return validation

# CLASS BARU UNTUK COMPREHENSIVE FINANCIAL ANALYSIS
class FinancialAnalyzer:
    def __init__(self, financial_statement):
        self.fs = financial_statement
        self.ratios = self.fs.get_financial_ratios()
        
    def analyze_profitability(self):
        """Analyze company profitability"""
        analysis = {
            'status': 'NEUTRAL',
            'strengths': [],
            'weaknesses': [],
            'recommendations': []
        }
        
        net_margin = self.ratios.get('net_margin', 0)
        
        if net_margin > 15:
            analysis['status'] = 'EXCELLENT'
            analysis['strengths'].append('Profitabilitas sangat baik')
        elif net_margin > 8:
            analysis['status'] = 'GOOD'
            analysis['strengths'].append('Profitabilitas baik')
        elif net_margin > 0:
            analysis['status'] = 'FAIR'
            analysis['weaknesses'].append('Profitabilitas rendah')
        else:
            analysis['status'] = 'POOR'
            analysis['weaknesses'].append('Perusahaan mengalami kerugian')
        
        return analysis
    
    def analyze_liquidity(self):
        """Analyze company liquidity"""
        analysis = {
            'status': 'NEUTRAL',
            'strengths': [],
            'weaknesses': [],
            'recommendations': []
        }
        
        current_ratio = self.ratios.get('current_ratio', 0)
        
        if current_ratio > 2:
            analysis['status'] = 'EXCELLENT'
            analysis['strengths'].append('Likuiditas sangat baik')
        elif current_ratio > 1.5:
            analysis['status'] = 'GOOD'
            analysis['strengths'].append('Likuiditas baik')
        elif current_ratio > 1:
            analysis['status'] = 'FAIR'
            analysis['weaknesses'].append('Likuiditas perlu diperhatikan')
        else:
            analysis['status'] = 'POOR'
            analysis['weaknesses'].append('Risiko likuiditas tinggi')
            analysis['recommendations'].append('Tingkatkan modal kerja atau restrukturisasi utang jangka pendek')
        
        return analysis
    
    def analyze_solvency(self):
        """Analyze company solvency"""
        analysis = {
            'status': 'NEUTRAL',
            'strengths': [],
            'weaknesses': [],
            'recommendations': []
        }
        
        debt_ratio = self.ratios.get('debt_ratio', 0)
        debt_to_equity = self.ratios.get('debt_to_equity', 0)
        
        if debt_ratio < 0.4:
            analysis['status'] = 'EXCELLENT'
            analysis['strengths'].append('Struktur modal sangat sehat')
        elif debt_ratio < 0.6:
            analysis['status'] = 'GOOD'
            analysis['strengths'].append('Struktur modal baik')
        elif debt_ratio < 0.8:
            analysis['status'] = 'FAIR'
            analysis['weaknesses'].append('Leverage cukup tinggi')
        else:
            analysis['status'] = 'POOR'
            analysis['weaknesses'].append('Risiko solvabilitas tinggi')
            analysis['recommendations'].append('Pertimbangkan untuk menambah modal atau mengurangi utang')
        
        if debt_to_equity > 2:
            analysis['weaknesses'].append('Rasio utang terhadap ekuitas terlalu tinggi')
            analysis['recommendations'].append('Kurangi ketergantungan pada pendanaan utang')
        
        return analysis
    
    def generate_comprehensive_report(self):
        """Generate comprehensive financial analysis report"""
        profitability = self.analyze_profitability()
        liquidity = self.analyze_liquidity()
        solvency = self.analyze_solvency()
        
        overall_status = 'NEUTRAL'
        if any(analysis['status'] == 'POOR' for analysis in [profitability, liquidity, solvency]):
            overall_status = 'POOR'
        elif all(analysis['status'] in ['EXCELLENT', 'GOOD'] for analysis in [profitability, liquidity, solvency]):
            overall_status = 'EXCELLENT'
        elif any(analysis['status'] == 'GOOD' for analysis in [profitability, liquidity, solvency]):
            overall_status = 'GOOD'
        
        report = {
            'overall_status': overall_status,
            'profitability': profitability,
            'liquidity': liquidity,
            'solvency': solvency,
            'key_ratios': self.ratios,
            'summary': {
                'revenue': self.fs.income_statement['revenue'],
                'net_income': self.fs.income_statement['net_income'],
                'total_assets': self.fs.balance_sheet['assets'],
                'total_equity': self.fs.balance_sheet['equity']
            }
        }
        
        return report

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Routes
@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return render_template('index.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
        
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        user = User.query.filter_by(username=username).first()
        
        if user and user.check_password(password):
            login_user(user)
            flash('Login berhasil! Selamat datang di Tandur Bawang.', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Username atau password salah!', 'error')
    
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
        
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        
        errors = []
        
        if not username or not email or not password:
            errors.append('Semua field harus diisi!')
        
        if User.query.filter_by(username=username).first():
            errors.append('Username sudah ada!')
        
        if User.query.filter_by(email=email).first():
            errors.append('Email sudah terdaftar!')
        
        if len(password) < 6:
            errors.append('Password harus minimal 6 karakter!')
            
        if errors:
            return render_template('register.html', errors=errors)
        
        new_user = User(username=username, email=email)
        new_user.set_password(password)
        
        db.session.add(new_user)
        db.session.commit()
        
        flash('Registrasi berhasil! Silakan login.', 'success')
        return redirect(url_for('login'))
    
    return render_template('register.html')

@app.route('/dashboard')
@login_required
def dashboard():
    total_accounts = Account.query.filter_by(is_active=True).count()
    total_transactions = Transaction.query.filter_by(created_by=current_user.id).count()
    total_journal_entries = JournalEntry.query.join(Transaction).filter(Transaction.created_by == current_user.id).count()
    
    recent_transactions = Transaction.query.filter_by(created_by=current_user.id).order_by(Transaction.created_at.desc()).limit(5).all()
    
    return render_template('dashboard.html', 
                         total_accounts=total_accounts,
                         total_transactions=total_transactions,
                         total_journal_entries=total_journal_entries,
                         recent_transactions=recent_transactions)

@app.route('/chart_of_accounts')
@login_required
def chart_of_accounts():
    accounts = Account.query.filter_by(is_active=True).order_by(Account.account_code).all()
    return render_template('ChartOfAccounts.html', accounts=accounts)

@app.route('/add_account', methods=['POST'])
@login_required
def add_account():
    if request.method == 'POST':
        account_code = request.form.get('account_code')
        account_name = request.form.get('account_name')
        account_type = request.form.get('account_type')
        category = request.form.get('category')
        normal_balance = request.form.get('normal_balance')
        description = request.form.get('description')
        
        # Validasi
        if not all([account_code, account_name, account_type, category, normal_balance]):
            flash('Semua field bertanda * harus diisi!', 'error')
            return redirect(url_for('chart_of_accounts'))
        
        # Cek apakah kode akun sudah ada
        if Account.query.filter_by(account_code=account_code).first():
            flash('Kode akun sudah ada!', 'error')
            return redirect(url_for('chart_of_accounts'))
        
        # Buat akun baru
        new_account = Account(
            account_code=account_code,
            account_name=account_name,
            account_type=account_type,
            category=category,
            normal_balance=normal_balance,
            description=description
        )
        
        try:
            db.session.add(new_account)
            db.session.commit()
            flash('Akun berhasil ditambahkan!', 'success')
        except Exception as e:
            db.session.rollback()
            flash('Gagal menambahkan akun: ' + str(e), 'error')
        
        return redirect(url_for('chart_of_accounts'))

@app.route('/accounts/<int:account_id>/toggle', methods=['POST'])
@login_required
def toggle_account(account_id):
    account = Account.query.get_or_404(account_id)
    account.is_active = not account.is_active
    
    try:
        db.session.commit()
        return jsonify({'success': True, 'is_active': account.is_active})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500

# ROUTE BARU UNTUK EDIT ACCOUNT
@app.route('/accounts/<int:account_id>/edit')
@login_required
def get_account(account_id):
    account = Account.query.get_or_404(account_id)
    return jsonify({
        'id': account.id,
        'account_code': account.account_code,
        'account_name': account.account_name,
        'account_type': account.account_type,
        'category': account.category,
        'normal_balance': account.normal_balance,
        'description': account.description,
        'is_active': account.is_active
    })

@app.route('/edit_account', methods=['POST'])
@login_required
def edit_account():
    account_id = request.form.get('account_id')
    account = Account.query.get_or_404(account_id)
    
    if account:
        account.account_code = request.form.get('account_code')
        account.account_name = request.form.get('account_name')
        account.account_type = request.form.get('account_type')
        account.category = request.form.get('category')
        account.normal_balance = request.form.get('normal_balance')
        account.description = request.form.get('description')
        account.is_active = request.form.get('is_active') == 'true'
        
        try:
            db.session.commit()
            return jsonify({'success': True, 'message': 'Akun berhasil diperbarui'})
        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'message': f'Gagal memperbarui akun: {str(e)}'})
    
    return jsonify({'success': False, 'message': 'Akun tidak ditemukan'})

@app.route('/transactions', methods=['GET', 'POST'])
@login_required
def transactions():
    if request.method == 'POST':
        date = request.form.get('date')
        description = request.form.get('description')
        account_debit = request.form.get('account_debit')
        account_credit = request.form.get('account_credit')
        amount = request.form.get('amount')
        
        try:
            amount = float(amount)
            if amount <= 0:
                flash('Jumlah harus lebih dari 0!', 'error')
                return redirect(url_for('transactions'))
        except ValueError:
            flash('Jumlah harus berupa angka!', 'error')
            return redirect(url_for('transactions'))
        
        if account_debit == account_credit:
            flash('Akun debit dan kredit tidak boleh sama!', 'error')
            return redirect(url_for('transactions'))
        
        debit_account = Account.query.filter_by(account_code=account_debit).first()
        credit_account = Account.query.filter_by(account_code=account_credit).first()
        
        if not debit_account or not credit_account:
            flash('Akun debit atau kredit tidak valid!', 'error')
            return redirect(url_for('transactions'))
        
        new_transaction = Transaction(
            date=datetime.strptime(date, '%Y-%m-%d'),
            description=description,
            account_debit=account_debit,
            account_credit=account_credit,
            amount=amount,
            created_by=current_user.id
        )
        
        db.session.add(new_transaction)
        db.session.commit()
        
        # Create journal entries with auto-ledger processing
        debit_entry = JournalEntry(
            date=new_transaction.date,
            description=description,
            account_code=account_debit,
            account_name=debit_account.account_name,
            debit=amount,
            credit=0,
            reference=f"TRX-{new_transaction.id}",
            transaction_id=new_transaction.id,
            created_by=current_user.id,
            ledger_processed=True,  # Auto-process to ledger
            ledger_date=datetime.now()
        )
        
        credit_entry = JournalEntry(
            date=new_transaction.date,
            description=description,
            account_code=account_credit,
            account_name=credit_account.account_name,
            debit=0,
            credit=amount,
            reference=f"TRX-{new_transaction.id}",
            transaction_id=new_transaction.id,
            created_by=current_user.id,
            ledger_processed=True,  # Auto-process to ledger
            ledger_date=datetime.now()
        )
        
        db.session.add(debit_entry)
        db.session.add(credit_entry)
        db.session.commit()
        
        flash('Transaksi berhasil ditambahkan dan diproses ke ledger!', 'success')
        return redirect(url_for('transactions'))
    
    accounts = Account.query.filter_by(is_active=True).order_by(Account.account_code).all()
    transactions_list = Transaction.query.filter_by(created_by=current_user.id).order_by(Transaction.date.desc()).all()
    
    total_amount = sum(transaction.amount for transaction in transactions_list)
    
    return render_template('transactions.html',
                         accounts=accounts,
                         transactions=transactions_list,
                         total_amount=total_amount,
                         today=datetime.now().strftime('%Y-%m-%d'))

@app.route('/transactions/delete/<int:id>', methods=['POST'])
@login_required
def delete_transaction(id):
    transaction = Transaction.query.get_or_404(id)
    
    if transaction.created_by != current_user.id:
        flash('Anda tidak memiliki izin untuk menghapus transaksi ini!', 'error')
        return redirect(url_for('transactions'))
    
    JournalEntry.query.filter_by(transaction_id=id).delete()
    
    db.session.delete(transaction)
    db.session.commit()
    
    flash('Transaksi berhasil dihapus!', 'success')
    return redirect(url_for('transactions'))

@app.route('/general_journal')
@login_required
def general_journal():
    # Get all transactions for the current user
    transactions_list = Transaction.query.filter_by(created_by=current_user.id)\
        .order_by(Transaction.date, Transaction.id).all()
    
    # Prepare transactions data with journal entries
    transactions = []
    total_debit = 0
    total_credit = 0
    
    for transaction in transactions_list:
        # Get journal entries for this transaction
        journal_entries = JournalEntry.query.filter_by(transaction_id=transaction.id)\
            .order_by(JournalEntry.debit.desc()).all()  # Debit first, then credit
        
        if len(journal_entries) == 2:  # Ensure we have both debit and credit entries
            debit_entry = None
            credit_entry = None
            
            for entry in journal_entries:
                if entry.debit > 0:
                    debit_entry = entry
                    total_debit += entry.debit
                else:
                    credit_entry = entry
                    total_credit += entry.credit
            
            if debit_entry and credit_entry:
                transactions.append({
                    'date': transaction.date,
                    'debit_entry': {
                        'account_name': debit_entry.account_name,
                        'account_code': debit_entry.account_code,
                        'debit': debit_entry.debit
                    },
                    'credit_entry': {
                        'account_name': credit_entry.account_name,
                        'account_code': credit_entry.account_code,
                        'credit': credit_entry.credit
                    }
                })
    
    # Get all journal entries for stats
    all_journal_entries = JournalEntry.query.filter_by(created_by=current_user.id).all()
    
    return render_template('general_journal.html',
                         journal_entries=all_journal_entries,
                         transactions=transactions,
                         total_debit=total_debit,
                         total_credit=total_credit)

@app.route('/general_ledger')
@login_required
def general_ledger():
    account_id = request.args.get('account_id')
    selected_account = None
    ledger_data = None
    
    # Use the new LedgerProcessor
    ledger_processor = LedgerProcessor(current_user.id)
    
    accounts = Account.query.filter_by(is_active=True).order_by(Account.account_code).all()
    
    if account_id:
        selected_account = Account.query.get(account_id)
        if selected_account:
            # Use LedgerProcessor for real-time ledger data
            ledger_data = ledger_processor.get_ledger_entries(
                account_code=selected_account.account_code
            )
    
    return render_template('general_ledger.html',
                         accounts=accounts,
                         selected_account=selected_account,
                         ledger_data=ledger_data)

@app.route('/trial_balance')
@login_required
def trial_balance():
    # Create TrialBalance object
    trial_balance_obj = TrialBalance()
    
    # Use LedgerProcessor to get account balances
    ledger_processor = LedgerProcessor(current_user.id)
    
    accounts = Account.query.filter_by(is_active=True).all()
    
    for account in accounts:
        # Get balance from ledger processor
        balance = ledger_processor.get_account_balance(account.account_code)
        
        if account.normal_balance == 'Debit':
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
            else:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
        else:  # Credit normal balance
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
            else:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
    
    # Get current period
    current_date = datetime.now()
    period = current_date.strftime('%B %Y')
    printed_date = current_date.strftime('%d/%m/%Y %H:%M')
    
    return render_template('trial_balance.html',
                         trial_balance=trial_balance_obj,
                         period=period,
                         printed_date=printed_date)

@app.route('/adjusting_entries')
@login_required
def adjusting_entries():
    # GET request - show adjusting entries
    adjusting_entries = AdjustingEntry.query.filter_by(created_by=current_user.id)\
        .order_by(AdjustingEntry.date.desc()).all()
    
    total_debit = sum(entry.amount for entry in adjusting_entries)
    total_credit = total_debit  # Adjusting entries should always be balanced
    
    accounts = Account.query.filter_by(is_active=True).order_by(Account.account_code).all()
    
    return render_template('adjusting_entries.html',
                         adjusting_entries=adjusting_entries,
                         total_debit=total_debit,
                         total_credit=total_credit,
                         accounts=accounts,
                         current_date=datetime.now())

@app.route('/add_adjusting_entry', methods=['GET', 'POST'])
@login_required
def add_adjusting_entry():
    if request.method == 'POST':
        # Handle form submission for new adjusting entry
        date = request.form.get('date')
        reference = request.form.get('reference')
        description = request.form.get('description')
        account_debit_code = request.form.get('account_debit')
        account_credit_code = request.form.get('account_credit')
        amount = request.form.get('amount')
        adjustment_type = request.form.get('adjustment_type')
        
        # Validasi
        if not all([date, reference, description, account_debit_code, account_credit_code, amount]):
            flash('Semua field bertanda * harus diisi!', 'error')
            return redirect(url_for('add_adjusting_entry'))
        
        # Get account names
        debit_account = Account.query.filter_by(account_code=account_debit_code).first()
        credit_account = Account.query.filter_by(account_code=account_credit_code).first()
        
        if not debit_account or not credit_account:
            flash('Akun debit atau kredit tidak valid!', 'error')
            return redirect(url_for('add_adjusting_entry'))
        
        if account_debit_code == account_credit_code:
            flash('Akun debit dan kredit tidak boleh sama!', 'error')
            return redirect(url_for('add_adjusting_entry'))
        
        # Check if reference already exists
        existing_ref = AdjustingEntry.query.filter_by(reference=reference).first()
        if existing_ref:
            flash('Nomor referensi sudah digunakan!', 'error')
            return redirect(url_for('add_adjusting_entry'))
        
        try:
            amount = float(amount)
            if amount <= 0:
                flash('Jumlah harus lebih dari 0!', 'error')
                return redirect(url_for('add_adjusting_entry'))
        except ValueError:
            flash('Jumlah harus berupa angka!', 'error')
            return redirect(url_for('add_adjusting_entry'))
        
        new_entry = AdjustingEntry(
            date=datetime.strptime(date, '%Y-%m-%d'),
            reference=reference,
            description=description,
            account_debit_code=account_debit_code,
            account_debit_name=debit_account.account_name,
            account_credit_code=account_credit_code,
            account_credit_name=credit_account.account_name,
            amount=amount,
            adjustment_type=adjustment_type,
            created_by=current_user.id
        )
        
        try:
            db.session.add(new_entry)
            db.session.commit()
            flash('Jurnal penyesuaian berhasil ditambahkan!', 'success')
            return redirect(url_for('adjusting_entries'))
        except Exception as e:
            db.session.rollback()
            flash('Gagal menambahkan jurnal penyesuaian: ' + str(e), 'error')
            return redirect(url_for('add_adjusting_entry'))
    
    # GET request - show form
    accounts = Account.query.filter_by(is_active=True).order_by(Account.account_code).all()
    return render_template('add_adjusting_entry.html', 
                         accounts=accounts,
                         today=datetime.now().strftime('%Y-%m-%d'))

@app.route('/adjusting_entries/delete/<int:id>', methods=['POST'])
@login_required
def delete_adjusting_entry(id):
    entry = AdjustingEntry.query.get_or_404(id)
    
    if entry.created_by != current_user.id:
        flash('Anda tidak memiliki izin untuk menghapus entri ini!', 'error')
        return redirect(url_for('adjusting_entries'))
    
    try:
        db.session.delete(entry)
        db.session.commit()
        flash('Jurnal penyesuaian berhasil dihapus!', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Gagal menghapus jurnal penyesuaian: ' + str(e), 'error')
    
    return redirect(url_for('adjusting_entries'))

@app.route('/financial_statements')
@login_required
def financial_statements():
    # Create TrialBalance first
    trial_balance_obj = TrialBalance()
    
    # Use LedgerProcessor to get account balances
    ledger_processor = LedgerProcessor(current_user.id)
    
    accounts = Account.query.filter_by(is_active=True).all()
    
    for account in accounts:
        # Get balance from ledger processor
        balance = ledger_processor.get_account_balance(account.account_code)
        
        if account.normal_balance == 'Debit':
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
            else:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
        else:  # Credit normal balance
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
            else:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
    
    # Create Financial Statement dengan class baru
    financial_stmt = FinancialStatement()
    income_stmt = financial_stmt.calculate_income_statement(trial_balance_obj)
    balance_sheet = financial_stmt.calculate_balance_sheet(trial_balance_obj)
    cash_flow = financial_stmt.calculate_cash_flow(trial_balance_obj)
    
    # Financial Analysis
    analyzer = FinancialAnalyzer(financial_stmt)
    analysis_report = analyzer.generate_comprehensive_report()
    
    return render_template('financial_statements.html',
                         income_statement=income_stmt,
                         balance_sheet=balance_sheet,
                         cash_flow=cash_flow,
                         financial_analysis=analysis_report,
                         period=financial_stmt.period,
                         current_date=datetime.now())

@app.route('/closing_entries')
@login_required
def closing_entries():
    # Create TrialBalance untuk closing process
    trial_balance_obj = TrialBalance()
    
    # Use LedgerProcessor to get account balances
    ledger_processor = LedgerProcessor(current_user.id)
    
    accounts = Account.query.filter_by(is_active=True).all()
    
    for account in accounts:
        # Get balance from ledger processor
        balance = ledger_processor.get_account_balance(account.account_code)
        
        if account.normal_balance == 'Debit':
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
            else:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
        else:  # Credit normal balance
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
            else:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
    
    # Gunakan ClosingProcessor class baru
    closing_processor = ClosingProcessor(current_user.id)
    closing_totals = closing_processor.calculate_totals(trial_balance_obj)
    closing_entries_list = closing_processor.generate_closing_entries(trial_balance_obj)
    is_valid = closing_processor.validate_closing_entries()
    
    # Get existing closing entries from database
    existing_entries = ClosingEntry.query.filter_by(created_by=current_user.id)\
        .order_by(ClosingEntry.date.desc()).all()
    
    total_debit = sum(entry.amount for entry in existing_entries)
    total_credit = total_debit  # Closing entries should always be balanced
    
    return render_template('closing_entries.html',
                         closing_entries=existing_entries,
                         closing_totals=closing_totals,
                         generated_entries=closing_entries_list,
                         is_valid=is_valid,
                         total_debit=total_debit,
                         total_credit=total_credit,
                         current_date=datetime.now())

@app.route('/process_closing_entries', methods=['POST'])
@login_required
def process_closing_entries():
    # Create TrialBalance untuk closing process
    trial_balance_obj = TrialBalance()
    
    # Use LedgerProcessor to get account balances
    ledger_processor = LedgerProcessor(current_user.id)
    
    accounts = Account.query.filter_by(is_active=True).all()
    
    for account in accounts:
        # Get balance from ledger processor
        balance = ledger_processor.get_account_balance(account.account_code)
        
        if account.normal_balance == 'Debit':
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
            else:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
        else:  # Credit normal balance
            if balance >= 0:
                trial_balance_obj.add_account_balance(account, 0, abs(balance))
            else:
                trial_balance_obj.add_account_balance(account, abs(balance), 0)
    
    # Gunakan ClosingProcessor class baru
    closing_processor = ClosingProcessor(current_user.id)
    closing_entries_list = closing_processor.generate_closing_entries(trial_balance_obj)
    
    # Save closing entries to database
    for entry_data in closing_entries_list:
        new_entry = ClosingEntry(
            date=datetime.now(),
            reference=entry_data['reference'],
            description=entry_data['description'],
            account_debit_code=entry_data['account_debit_code'],
            account_debit_name=entry_data['account_debit_name'],
            account_credit_code=entry_data['account_credit_code'],
            account_credit_name=entry_data['account_credit_name'],
            amount=entry_data['amount'],
            entry_type=entry_data['entry_type'],
            created_by=current_user.id
        )
        db.session.add(new_entry)
    
    try:
        db.session.commit()
        flash('Jurnal penutup berhasil diproses!', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Gagal memproses jurnal penutup: ' + str(e), 'error')
    
    return redirect(url_for('closing_entries'))

@app.route('/post_closing_trial_balance')
@login_required
def post_closing_trial_balance():
    # Gunakan PostClosingTrialBalance class baru
    post_closing_tb = PostClosingTrialBalance()
    
    # Only include real accounts (Asset, Liability, Equity)
    real_account_types = ['Aset', 'Kewajiban', 'Ekuitas']
    accounts = Account.query.filter_by(is_active=True)\
        .filter(Account.account_type.in_(real_account_types))\
        .all()
    
    # Use LedgerProcessor to get account balances
    ledger_processor = LedgerProcessor(current_user.id)
    
    for account in accounts:
        # Get final balances after closing from ledger
        balance = ledger_processor.get_account_balance(account.account_code)
        
        if account.normal_balance == 'Debit':
            if balance >= 0:
                post_closing_tb.add_real_account_balance(account, abs(balance), 0)
            else:
                post_closing_tb.add_real_account_balance(account, 0, abs(balance))
        else:  # Credit normal balance
            if balance >= 0:
                post_closing_tb.add_real_account_balance(account, 0, abs(balance))
            else:
                post_closing_tb.add_real_account_balance(account, abs(balance), 0)
    
    # Get closing entries count
    closing_entries_count = ClosingEntry.query.filter_by(created_by=current_user.id).count()
    post_closing_tb.closing_entries_count = closing_entries_count
    
    # Get summary and validation
    summary = post_closing_tb.get_summary()
    validation = post_closing_tb.validate_for_new_period()
    
    current_date = datetime.now()
    period = current_date.strftime('%B %Y')
    printed_date = current_date.strftime('%d/%m/%Y %H:%M')
    
    return render_template('post_closing_trial_balance.html',
                         trial_balance_data=post_closing_tb.real_accounts_data,
                         total_debit=post_closing_tb.total_debit,
                         total_credit=post_closing_tb.total_credit,
                         summary=summary,
                         validation=validation,
                         period=period,
                         printed_date=printed_date,
                         next_period=post_closing_tb.next_period)

@app.route('/adjusted_trial_balance')
@login_required
def adjusted_trial_balance():
    return render_template('adjusted_trial_balance.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Anda telah logout.', 'info')
    return redirect(url_for('index'))

def init_db():
    with app.app_context():
        db.create_all()
        
        if not User.query.filter_by(username='admin').first():
            admin_user = User(username='admin', email='admin@tandurbawang.com')
            admin_user.set_password('admin123')
            db.session.add(admin_user)
            db.session.commit()
            print("Default user created: admin / admin123")
        
        default_accounts = [
            {'code': '1101', 'name': 'Kas', 'type': 'Aset', 'category': 'Kas & Bank', 'normal_balance': 'Debit'},
            {'code': '1102', 'name': 'Bank', 'type': 'Aset', 'category': 'Kas & Bank', 'normal_balance': 'Debit'},
            {'code': '1201', 'name': 'Persediaan Bibit', 'type': 'Aset', 'category': 'Persediaan', 'normal_balance': 'Debit'},
            {'code': '1202', 'name': 'Persediaan Plastik Mulsa', 'type': 'Aset', 'category': 'Persediaan', 'normal_balance': 'Debit'},
            {'code': '1203', 'name': 'Persediaan Pupuk Podska', 'type': 'Aset', 'category': 'Persediaan', 'normal_balance': 'Debit'},
            {'code': '1204', 'name': 'Persediaan Pupuk Kandang', 'type': 'Aset', 'category': 'Persediaan', 'normal_balance': 'Debit'},
            {'code': '1205', 'name': 'Persediaan Insektisida', 'type': 'Aset', 'category': 'Persediaan', 'normal_balance': 'Debit'},
            {'code': '1206', 'name': 'Persediaan Karung Kemasan', 'type': 'Aset', 'category': 'Persediaan', 'normal_balance': 'Debit'},
            {'code': '1210', 'name': 'Peralatan', 'type': 'Aset', 'category': 'Aktiva Tetap', 'normal_balance': 'Debit'},
            {'code': '1211', 'name': 'Kendaraan', 'type': 'Aset', 'category': 'Aktiva Tetap', 'normal_balance': 'Debit'},
            {'code': '2101', 'name': 'Utang Usaha', 'type': 'Kewajiban', 'category': 'Utang Jangka Pendek', 'normal_balance': 'Kredit'},
            {'code': '2102', 'name': 'Utang Gaji', 'type': 'Kewajiban', 'category': 'Utang Jangka Pendek', 'normal_balance': 'Kredit'},
            {'code': '3101', 'name': 'Modal Disetor', 'type': 'Ekuitas', 'category': 'Modal', 'normal_balance': 'Kredit'},
            {'code': '3102', 'name': 'Prive', 'type': 'Ekuitas', 'category': 'Modal', 'normal_balance': 'Debit'},
            {'code': '3201', 'name': 'Ikhtisar Laba Rugi', 'type': 'Ekuitas', 'category': 'Modal', 'normal_balance': 'Kredit'},
            {'code': '4101', 'name': 'Penjualan Bawang Merah', 'type': 'Pendapatan', 'category': 'Pendapatan', 'normal_balance': 'Kredit'},
            {'code': '5101', 'name': 'Beban Gaji & Upah', 'type': 'Beban', 'category': 'Beban Operasional', 'normal_balance': 'Debit'},
            {'code': '5102', 'name': 'Beban Transportasi', 'type': 'Beban', 'category': 'Beban Operasional', 'normal_balance': 'Debit'},
            {'code': '5103', 'name': 'Beban Perbaikan Alat', 'type': 'Beban', 'category': 'Beban Operasional', 'normal_balance': 'Debit'},
            {'code': '5104', 'name': 'Beban Penyusutan Kendaraan', 'type': 'Beban', 'category': 'Beban Operasional', 'normal_balance': 'Debit'},
            {'code': '5105', 'name': 'Beban Penyusutan Alat Peralatan', 'type': 'Beban', 'category': 'Beban Operasional', 'normal_balance': 'Debit'},
            {'code': '5301', 'name': 'Beban Persediaan Terpakai (HPP)', 'type': 'Beban', 'category': 'Beban Pokok Penjualan', 'normal_balance': 'Debit'},
            {'code': '5302', 'name': 'Beban Kerusakan Hasil Panen', 'type': 'Beban', 'category': 'Beban Pokok Penjualan', 'normal_balance': 'Debit'},
        ]
        
        for acc_data in default_accounts:
            if not Account.query.filter_by(account_code=acc_data['code']).first():
                account = Account(
                    account_code=acc_data['code'],
                    account_name=acc_data['name'],
                    account_type=acc_data['type'],
                    category=acc_data['category'],
                    normal_balance=acc_data['normal_balance']
                )
                db.session.add(account)
        
        db.session.commit()
        print("Default accounts created successfully!")

if __name__ == '__main__':
    init_db()
    app.run(debug=True)