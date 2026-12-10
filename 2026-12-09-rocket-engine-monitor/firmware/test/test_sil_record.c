/* test_sil_record.c : host commands, RECORD mode, log readback through
 * LOG_DUMP, LOG_ERASE and receive error counting (docs/ICD.md 2, 3, 4, 8).
 *
 * ICD section 2: only transport errors (bad COBS, bad CRC, a decoded frame
 * shorter than the 8 byte header) are dropped and counted in
 * HEALTH.rx_errors. An intact command with the wrong payload length gets
 * exactly one ACK BAD_LEN and an unknown cmd_id gets ACK UNKNOWN; neither
 * is counted. */
#include <math.h>
#include "rems_icd.h"
#include "sil_run.h"
#include "tst.h"

static sil_t h;

static int cmd(uint8_t id, const uint8_t *p, size_t n, double timeout)
{
    uint16_t seq = sil_send(&h, id, p, n);
    int st = sil_wait_ack(&h, id, seq, timeout);
    sil_run_until(&h, sim_now_s() + 0.05);
    TST_EQ(sil_count_acks(&h, id, seq), 1); /* exactly one ACK per command */
    return st;
}

static void test_commands(void)
{
    TST_EQ(sil_start(&h, "nominal", 3), 0);
    sil_run_until(&h, 2.0);
    TST_EQ(cmd(REMS_CMD_PING, NULL, 0, 0.5), REMS_ACK_OK);
    uint32_t n_info = h.n_info;
    TST_EQ(cmd(REMS_CMD_GET_INFO, NULL, 0, 0.5), REMS_ACK_OK);
    TST_EQ(h.n_info, n_info + 1);
    uint32_t n_cfg = h.n_config;
    TST_EQ(cmd(REMS_CMD_GET_CONFIG, NULL, 0, 0.5), REMS_ACK_OK);
    sil_run_until(&h, sim_now_s() + 0.2);
    TST_EQ(h.n_config - n_cfg, REMS_CH_COUNT);
    TST_EQ(cmd(0x9E, NULL, 0, 0.5), REMS_ACK_UNKNOWN);
    TST_EQ(cmd(REMS_CMD_SET_MODE, NULL, 0, 0.5), REMS_ACK_BAD_LEN); /* u8 missing */
    const uint8_t extra = 1;
    TST_EQ(cmd(REMS_CMD_PING, &extra, 1, 0.5), REMS_ACK_BAD_LEN);   /* 1 byte too many */
    const uint8_t safe = REMS_MODE_SAFE, junk = 9;
    TST_EQ(cmd(REMS_CMD_SET_MODE, &safe, 1, 0.5), REMS_ACK_BAD_ARG);
    TST_EQ(cmd(REMS_CMD_SET_MODE, &junk, 1, 0.5), REMS_ACK_BAD_ARG);
    uint8_t cal[9] = {REMS_CH_AIN3};
    sh_put_f32(&cal[1], 100.0f);
    sh_put_f32(&cal[5], 0.0f);
    TST_EQ(cmd(REMS_CMD_SET_CAL, cal, sizeof cal, 0.5), REMS_ACK_BAD_STATE); /* not in CAL */
    uint8_t bad_magic[4];
    sh_put_u32(bad_magic, 0x12345678u);
    TST_EQ(cmd(REMS_CMD_LOG_ERASE, bad_magic, 4, 0.5), REMS_ACK_BAD_ARG);
    TST_EQ(h.tlm.mode, REMS_MODE_MONITOR);
}

static void test_rx_errors_counted(void)
{
    sil_run_until(&h, sim_now_s() + 1.1);
    TST_ASSERT(h.have_health);
    uint32_t before = h.health.rx_errors;
    int acks = h.n_ack;
    /* bad CRC: valid COBS, one payload bit flipped */
    uint8_t wire[REMS_MAX_WIRE];
    size_t n = sh_frame(wire, REMS_CMD_PING, 500, 0, NULL, 0);
    wire[2] ^= 0x01;
    sim_link_send(wire, n);
    /* bad COBS: a code byte pointing past the end of the frame */
    const uint8_t junk[4] = {0x09, 0x11, 0x22, 0x00};
    sim_link_send(junk, sizeof junk);
    /* valid COBS, but only 4 bytes decoded: shorter than the 8 byte header */
    const uint8_t stub[4] = {REMS_CMD_PING, 0x00, 0x01, 0x02};
    n = sh_cobs_encode(stub, sizeof stub, wire);
    wire[n++] = 0x00;
    sim_link_send(wire, n);
    /* intact (COBS and CRC good), SET_MODE without its u8 mode: answered
     * with ACK BAD_LEN and not counted as a receive error */
    n = sh_frame(wire, REMS_CMD_SET_MODE, 501, 0, NULL, 0);
    sim_link_send(wire, n);
    /* a good frame afterwards must still be accepted (resynchronised) */
    TST_EQ(cmd(REMS_CMD_PING, NULL, 0, 0.5), REMS_ACK_OK);
    TST_EQ(sil_count_acks(&h, REMS_CMD_SET_MODE, 501), 1);
    TST_EQ(sil_wait_ack(&h, REMS_CMD_SET_MODE, 501, 0.0), REMS_ACK_BAD_LEN);
    TST_EQ(h.n_ack, acks + 2); /* BAD_LEN and the PING, nothing for the rest */
    sil_run_until(&h, sim_now_s() + 1.2);
    TST_EQ(h.health.rx_errors - before, 3); /* CRC, COBS, short */
}

static void test_record_and_dump(void)
{
    const uint8_t rec = REMS_MODE_RECORD, mon = REMS_MODE_MONITOR;
    double t_start = sim_now_s();
    TST_EQ(cmd(REMS_CMD_SET_MODE, &rec, 1, 0.5), REMS_ACK_OK);
    sil_run_until(&h, sim_now_s() + 0.1);
    TST_EQ(h.tlm.mode, REMS_MODE_RECORD);
    TST_ASSERT(sim_out_state(HAL_OUT_LED_LOG));
    int e = sil_find_event(&h, REMS_EV_LOG_START, (uint32_t)(t_start * 1000.0));
    TST_ASSERT(e >= 0);
    if (e >= 0) {
        TST_NEAR(h.ev[e].e.value, 0.0, 1e-6); /* blank flash: first record */
    }
    uint8_t cal[9] = {REMS_CH_AIN3};
    sh_put_f32(&cal[1], 100.0f);
    sh_put_f32(&cal[5], 0.0f);
    TST_EQ(cmd(REMS_CMD_SET_CAL, cal, sizeof cal, 0.5), REMS_ACK_BAD_STATE);
    sil_run_until(&h, sim_now_s() + 3.0);
    TST_EQ(cmd(REMS_CMD_SET_MODE, &mon, 1, 0.5), REMS_ACK_OK);
    sil_run_until(&h, sim_now_s() + 0.2);
    TST_ASSERT(!sim_out_state(HAL_OUT_LED_LOG));
    e = sil_find_event(&h, REMS_EV_LOG_STOP, (uint32_t)(t_start * 1000.0));
    TST_ASSERT(e >= 0);
    double written = e >= 0 ? (double)h.ev[e].e.value : 0.0;
    TST_ASSERT(written >= 300.0 && written <= 330.0); /* 100 Hz for ~3.1 s */
    sil_run_until(&h, sim_now_s() + 1.1);
    TST_NEAR(h.health.log_records, written, 8.0);
    TST_EQ(h.tlm.fault & ((1u << REMS_F_FLASH_COMM) | (1u << REMS_F_LOG_FULL)), 0);

    /* dump the first 120 records */
    uint8_t dump[8];
    sh_put_u32(&dump[0], 0);
    sh_put_u32(&dump[4], 120);
    uint32_t tlm0 = h.n_tlm, gap0 = h.max_tlm_gap_ms;
    double t0 = sim_now_s();
    h.max_tlm_gap_ms = 0;
    TST_EQ(cmd(REMS_CMD_LOG_DUMP, dump, sizeof dump, 0.5), REMS_ACK_OK);
    sil_run_until(&h, sim_now_s() + 0.5);
    TST_EQ(h.n_log, 120);
    TST_ASSERT(h.max_tlm_gap_ms <= 20); /* TLM never starved by the dump */
    TST_ASSERT((double)(h.n_tlm - tlm0) >= (sim_now_s() - t0) * 100.0 * 0.9);
    h.max_tlm_gap_ms = gap0 > h.max_tlm_gap_ms ? gap0 : h.max_tlm_gap_ms;
    uint32_t prev_t = 0;
    int bad_crc = 0, bad_seq = 0, bad_val = 0;
    for (int i = 0; i < h.n_log; i++) {
        sh_log_rec_t r;
        sh_log_rec(h.log[i], &r);
        if (r.erased || !r.crc_ok) {
            bad_crc++;
            continue;
        }
        if (h.log_index[i] != (uint32_t)i || (i > 0 && (r.t_ms - prev_t < 5u || r.t_ms - prev_t > 15u))) {
            bad_seq++;
        }
        prev_t = r.t_ms;
        if (r.mode != REMS_MODE_RECORD || r.session != h.info.boot_count ||
            fabs(r.tc1 * 0.1 - 22.0) > 1.5 || fabs(r.vbus * 1e-3 - 12.0) > 0.05 ||
            fabs(r.ibus * 1e-3 - 0.2) > 0.01 || fabs(r.ain[2] * 0.1 - 35.0) > 1.0 ||
            fabs(r.cj1 * 0.1 - 24.0) > 1.0) {
            bad_val++;
        }
        /* the same bytes are in the NOR array at the documented address */
        uint8_t raw[REMS_LOG_REC_LEN];
        sim_flash_read(0x010000u + (uint32_t)i * REMS_LOG_REC_LEN, raw, sizeof raw);
        if (memcmp(raw, h.log[i], sizeof raw) != 0) {
            bad_seq++;
        }
    }
    TST_EQ(bad_crc, 0);
    TST_EQ(bad_seq, 0);
    TST_EQ(bad_val, 0);
    /* the record after the last written one is erased in flash */
    uint8_t raw[REMS_LOG_REC_LEN];
    sim_flash_read(0x010000u + (uint32_t)(h.health.log_records + 8u) * REMS_LOG_REC_LEN, raw, sizeof raw);
    sh_log_rec_t r;
    sh_log_rec(raw, &r);
    TST_ASSERT(r.erased);
}

static void test_erase(void)
{
    uint8_t magic[4];
    sh_put_u32(magic, REMS_ERASE_MAGIC);
    double t = sim_now_s();
    int st = cmd(REMS_CMD_LOG_ERASE, magic, 4, 1.0);
    TST_ASSERT(st == REMS_ACK_OK || st == REMS_ACK_BUSY);
    sil_run_until(&h, sim_now_s() + 3.0);
    TST_ASSERT(sil_find_event(&h, REMS_EV_LOG_ERASED, (uint32_t)(t * 1000.0)) >= 0);
    TST_EQ(h.health.log_records, 0);
    uint8_t raw[REMS_LOG_REC_LEN];
    sim_flash_read(0x010000u, raw, sizeof raw);
    sh_log_rec_t r;
    sh_log_rec(raw, &r);
    TST_ASSERT(r.erased);
    TST_EQ(h.rx.n_crc_err + h.rx.n_cobs_err, 0);
    TST_EQ(h.seq_gaps, 0);
    TST_EQ(h.n_bad_len, 0);
}

int main(void)
{
    TST_RUN(test_commands);
    TST_RUN(test_rx_errors_counted);
    TST_RUN(test_record_and_dump);
    TST_RUN(test_erase);
    if (tst_failed) {
        sil_print_events(&h, stderr);
    }
    sim_shutdown();
    return TST_DONE();
}
