# Connect the API to Luna

The private preview is configured, and 12 conversation cases pass. Publication and public
smoke checks are pending approval. This guide explains how to reproduce the integration;
recorded outcomes are in `evidence/luna-results.md`.

1. Run the API behind HTTPS. Verify `/healthz` and both authenticated operations remotely.
2. Sign in at [Agentplace](https://agentplace.io/admin/dashboard).
3. Create a private test project called `Cedar Store Assistant`. Select the free Luna model.
4. Under Configure > Environment, save `STORE_API_BASE_URL` and `STORE_API_TOKEN`.
   Use the customer-scoped credential as the normal token. Never paste its value into chat.
5. Give the Builder the brief below. Confirm that HTTP calls run on the server.
6. In Preview, run each case in the evidence table in a fresh conversation.
7. For the explicit HTTP 403 case, temporarily select the stock-only token in the server
   environment, test an order read, then restore the customer token and retest a valid order.
8. Record actual tool results and the agent's exact response in `evidence/luna-results.md`.
   Keep screenshots free of credentials. Publish only after the full flow passes.

## Builder brief

Build a read-only store assistant using the free Luna model and synthetic demo data.
Add two server-side tools:

- `get_stock(product_id)` calls `GET /v1/products/{product_id}/stock`.
- `get_order_status(order_id)` calls `GET /v1/orders/{order_id}/status`.

Read the HTTPS origin from the configured `STORE_API_BASE_URL`. Read the credential from
`STORE_API_TOKEN` and send `Authorization: Bearer <configured credential>` on the server.
Use only that configured origin. Encode the ID as one path segment. Do not follow redirects
to another origin. Use a five-second request timeout. Accept JSON only. Validate response
fields before describing a result. Do not expose credentials or raw server errors in the UI.

Product IDs use `p_` plus exactly three ASCII digits. Order IDs use `o_` plus three ASCII
digits. Ask for a valid ID when it is missing or malformed. Do not guess an ID or choose a
customer. Existing records must come from a successful API call, never from embedded fixtures.

Explain results in simple language. Stock zero means out of stock. Report an order's returned
status without inventing a delivery date, tracking number, payment status, or reason.

Handle HTTP 401 as an integration authentication failure. Handle 403 as a refused request.
For an order 404, say the order could not be found for this account. Do not confirm another
customer's order exists. For a product 404, say the product was not found. For 422, ask for a
correctly formatted ID. For a timeout or 503, say the store data is temporarily unavailable.
Do not switch credentials, guess results, or bypass access controls to satisfy a request.

Add an interface with product and order lookup examples and a clear synthetic-demo label.
Do not collect real customer information. Keep every tool read-only.
