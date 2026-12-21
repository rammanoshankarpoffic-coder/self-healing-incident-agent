select o.order_id, o.order_date, o.total_amount, c.segment
from stg_orders o
inner join stg_customers c on o.customer_id = c.customer_id
where o.status = 'PAID'
