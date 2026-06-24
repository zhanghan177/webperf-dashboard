-- Seed site_config for the demo sites so GET /config and the dashboard work
-- immediately after `make up`, before any traffic. Idempotent: re-running leaves
-- existing rows untouched.

INSERT INTO site_config (site_id, sampling_rate, experiments) VALUES
  ('acme', 1.0,
    '[{"id":"exp1","name":"hero-cta","variant":"B"},
      {"id":"exp2","name":"pricing-layout","variant":"A"}]'::jsonb),
  ('globex', 0.5,
    '[{"id":"exp3","name":"checkout-flow","variant":"control"}]'::jsonb)
ON CONFLICT (site_id) DO NOTHING;
