-- Ingest telemetry satu round-trip + contiguous recv_order + stats + idempotensi.
CREATE OR REPLACE FUNCTION kapuas.ingest_telemetry(
    p_msg_id text,
    p_station_id text,
    p_ts_utc timestamptz,
    p_seq bigint,
    p_water_level_m double precision,
    p_discharge_m3s double precision,
    p_battery_pct double precision,
    p_rssi_dbm double precision,
    p_source text,
    p_received_at timestamptz,
    p_received_total bigint,
    p_duplicates bigint,
    p_last_msg_at timestamptz
)
RETURNS TABLE(is_duplicate boolean, order_no bigint, recv_order bigint)
LANGUAGE plpgsql
AS $$
DECLARE
    v_existing bigint;
    v_order bigint;
    v_recv bigint;
BEGIN
    PERFORM pg_advisory_xact_lock(82026012026);

    SELECT gr.recv_order INTO v_existing
    FROM kapuas.gateway_received gr
    WHERE gr.msg_id = p_msg_id;

    SELECT coalesce(max(gr.recv_order), 0) INTO v_recv
    FROM kapuas.gateway_received gr;

    IF v_existing IS NOT NULL THEN
        is_duplicate := true;
        order_no := v_existing;
        recv_order := v_recv;
    ELSE
        INSERT INTO kapuas.readings
            (msg_id,station_id,ts_utc,seq,water_level_m,discharge_m3s,
             battery_pct,rssi_dbm,source,received_at)
        VALUES
            (p_msg_id,p_station_id,p_ts_utc,p_seq,p_water_level_m,p_discharge_m3s,
             p_battery_pct,p_rssi_dbm,p_source,p_received_at)
        ON CONFLICT (msg_id) DO NOTHING;

        v_order := v_recv + 1;
        INSERT INTO kapuas.gateway_received
            (msg_id,kind,priority,station_id,received_at,recv_order)
        VALUES (p_msg_id,'telemetry',1,p_station_id,p_received_at,v_order)
        ON CONFLICT (msg_id) DO NOTHING;

        is_duplicate := false;
        order_no := v_order;
        recv_order := v_order;
    END IF;

    INSERT INTO kapuas.gateway_stats (key,value) VALUES
        ('received_total', p_received_total::text),
        ('duplicates', (p_duplicates + CASE WHEN v_existing IS NOT NULL THEN 1 ELSE 0 END)::text),
        ('last_msg_at', p_last_msg_at::text),
        ('recv_order', recv_order::text)
    ON CONFLICT (key) DO UPDATE SET value = excluded.value;

    RETURN QUERY SELECT is_duplicate, order_no, recv_order;
END;
$$;
