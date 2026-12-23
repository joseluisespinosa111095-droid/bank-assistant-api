"""Direct sales and immutable line snapshots. Prices and discounts in MXN cents."""
from alembic import op
import sqlalchemy as sa

revision = '029'
down_revision = '028'
branch_labels = depends_on = None


def sale_checks():
    # SQLite's batch table rebuild omits unnamed checks from revision 021.
    if op.get_bind().dialect.name != 'sqlite':
        return ()
    return (
        sa.CheckConstraint("total > 0 AND deposit >= 0 AND deposit <= total"),
        sa.CheckConstraint("(months = 0 AND deposit = total AND first_due IS NULL) OR "
                           "(months BETWEEN 1 AND 120 AND total - deposit >= months AND first_due IS NOT NULL)"),
    )


def upgrade():
    with op.batch_alter_table('commerce_sales', table_args=sale_checks()) as b:
        for col in ('quote_id', 'customer_id'):
            b.alter_column(col, existing_type=sa.Integer(), nullable=True)
        b.add_column(sa.Column('lines', sa.JSON()))
        b.add_column(sa.Column('direct_key', sa.String(36)))
        b.create_unique_constraint('uq_sale_direct_key', ['tenant_id','direct_key'])
        b.create_check_constraint('ck_sale_origin', '(quote_id IS NULL) = (direct_key IS NOT NULL)')
        b.create_check_constraint('ck_sale_walk_in', 'customer_id IS NOT NULL OR (months = 0 AND quote_id IS NULL)')
    db = op.get_bind()
    sales = sa.table('commerce_sales', sa.column('id'), sa.column('lines', sa.JSON()))
    # Copy the sold quote, never the current catalog. Keep the original sale totals.
    rows = db.execute(sa.text("""
        SELECT s.id, i.description, i.quantity, i.unit_price, i.subtotal
        FROM commerce_sales s JOIN commerce_quotes q ON s.quote_id=q.id AND s.tenant_id=q.tenant_id
        JOIN commerce_quote_items i ON i.quote_id=q.id ORDER BY s.id,i.id
    """))
    from itertools import groupby
    from decimal import Decimal
    def scaled(value):
        return int(Decimal(str(value))*100)
    for sid, group in groupby(rows, lambda row: row.id):
        lines = [dict(description=r.description, quantity100=scaled(r.quantity),
                      price=scaled(r.unit_price), discount=0, subtotal=scaled(r.subtotal)) for r in group]
        db.execute(sales.update().where(sales.c.id == sid).values(lines=lines))


def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM commerce_sales WHERE quote_id IS NULL LIMIT 1')).first():
        raise RuntimeError('Cannot discard direct sales.')
    with op.batch_alter_table('commerce_sales', table_args=sale_checks()) as b:
        b.drop_constraint('ck_sale_origin', type_='check')
        b.drop_constraint('ck_sale_walk_in', type_='check')
        b.drop_constraint('uq_sale_direct_key', type_='unique')
        b.drop_column('direct_key')
        b.drop_column('lines')
        for col in ('quote_id','customer_id'):
            b.alter_column(col, existing_type=sa.Integer(), nullable=False)
