/* What dav1d reads in the headers of AV1. dav1d_headers LIBRARY FILE, where the file has packets, each behind its length in 4 bytes, the lowest first.
   For every picture, those that aren't shown too, a line with the number of its packet, and then lines with a name and numbers. */
#include <dav1d/dav1d.h>
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ONE(name, value) printf(name " %lld\n", (long long)(value))
#define MANY(name, count, value) do { printf(name); for (int i = 0; i < (count); i++) printf(" %lld", (long long)(value)); printf("\n"); } while (0)

static void say(const Dav1dFrameHeader *h)
{
    ONE("type", h->frame_type); ONE("width", h->width[0]); ONE("upscaled", h->width[1]); ONE("height", h->height); ONE("hint", h->frame_offset);
    ONE("showable", h->showable_frame); ONE("resilient", h->error_resilient_mode); ONE("no_cdf_update", h->disable_cdf_update); ONE("no_cdf_end", !h->refresh_context);
    ONE("screen_tools", h->allow_screen_content_tools); ONE("integer_mv", h->force_integer_mv); ONE("own_size", h->frame_size_override); ONE("primary", h->primary_ref_frame);
    ONE("refresh", h->refresh_frame_flags); ONE("render_width", h->render_width); ONE("render_height", h->render_height); ONE("denom", h->super_res.width_scale_denominator); ONE("superres", h->super_res.enabled);
    ONE("intrabc", h->allow_intrabc); ONE("short_refs", h->frame_ref_short_signaling); MANY("ref", 7, h->refidx[i]); ONE("fine_mv", h->hp); ONE("filter", h->subpel_filter_mode);
    ONE("motion_modes", h->switchable_motion_mode); ONE("ref_mvs", h->use_ref_frame_mvs);
    ONE("uniform", h->tiling.uniform); ONE("size_bytes", h->tiling.n_bytes); ONE("columns_log2", h->tiling.log2_cols); ONE("rows_log2", h->tiling.log2_rows); ONE("columns", h->tiling.cols); ONE("rows", h->tiling.rows);
    MANY("column", h->tiling.cols, h->tiling.col_start_sb[i]); MANY("row", h->tiling.rows, h->tiling.row_start_sb[i]); ONE("context_tile", h->tiling.update);
    ONE("q", h->quant.yac); ONE("q_y_dc", h->quant.ydc_delta); ONE("q_u_dc", h->quant.udc_delta); ONE("q_u_ac", h->quant.uac_delta); ONE("q_v_dc", h->quant.vdc_delta); ONE("q_v_ac", h->quant.vac_delta);
    ONE("matrices", h->quant.qm); ONE("qm_y", h->quant.qm_y); ONE("qm_u", h->quant.qm_u); ONE("qm_v", h->quant.qm_v);
    ONE("segments", h->segmentation.enabled); ONE("segment_map", h->segmentation.update_map); ONE("segment_temporal", h->segmentation.temporal); ONE("segment_data", h->segmentation.update_data);
    for (int s = 0; s < 8; s++) {
        const Dav1dSegmentationData *d = &h->segmentation.seg_data.d[s];
        printf("segment%d %d %d %d %d %d %d %d %d\n", s, d->delta_q, d->delta_lf_y_v, d->delta_lf_y_h, d->delta_lf_u, d->delta_lf_v, d->ref, d->skip, d->globalmv);
    }
    ONE("delta_q", h->delta.q.present); ONE("delta_q_res", h->delta.q.res_log2); ONE("delta_lf", h->delta.lf.present); ONE("delta_lf_res", h->delta.lf.res_log2); ONE("delta_lf_multi", h->delta.lf.multi);
    ONE("all_lossless", h->all_lossless); printf("level %d %d %d %d\n", h->loopfilter.level_y[0], h->loopfilter.level_y[1], h->loopfilter.level_u, h->loopfilter.level_v);
    ONE("sharpness", h->loopfilter.sharpness); ONE("lf_deltas", h->loopfilter.mode_ref_delta_enabled); ONE("lf_update", h->loopfilter.mode_ref_delta_update);
    MANY("ref_delta", 8, h->loopfilter.mode_ref_deltas.ref_delta[i]); MANY("mode_delta", 2, h->loopfilter.mode_ref_deltas.mode_delta[i]);
    ONE("damping", h->cdef.damping); ONE("cdef_bits", h->cdef.n_bits); MANY("cdef_y", 1 << h->cdef.n_bits, h->cdef.y_strength[i]); MANY("cdef_uv", 1 << h->cdef.n_bits, h->cdef.uv_strength[i]);
    MANY("lr_type", 3, h->restoration.type[i]); MANY("lr_size", 2, 1 << h->restoration.unit_size[i]);
    ONE("tx_mode", h->txfm_mode); ONE("compound", h->switchable_comp_refs); ONE("may_skip", h->skip_mode_allowed); ONE("skip_mode", h->skip_mode_enabled); MANY("skip_refs", 2, h->skip_mode_refs[i]);
    ONE("warped", h->warp_motion); ONE("reduced_tx", h->reduced_txtp_set); MANY("motion_type", 7, h->gmv[i].type); MANY("motion", 42, h->gmv[i / 6].matrix[i % 6]);
    const Dav1dFilmGrainData *g = &h->film_grain.data;
    ONE("grain", h->film_grain.present); ONE("grain_update", h->film_grain.update); ONE("grain_seed", g->seed); MANY("grain_y", 2 * g->num_y_points, g->y_points[i / 2][i % 2]); ONE("grain_from_luma", g->chroma_scaling_from_luma);
    MANY("grain_cb", 2 * g->num_uv_points[0], g->uv_points[0][i / 2][i % 2]); MANY("grain_cr", 2 * g->num_uv_points[1], g->uv_points[1][i / 2][i % 2]);
    ONE("grain_scaling", g->scaling_shift); ONE("grain_lag", g->ar_coeff_lag); MANY("grain_around_y", 24, g->ar_coeffs_y[i]); MANY("grain_around_cb", 25, g->ar_coeffs_uv[0][i]); MANY("grain_around_cr", 25, g->ar_coeffs_uv[1][i]);
    ONE("grain_shift", g->ar_coeff_shift); ONE("grain_scale_shift", g->grain_scale_shift); printf("grain_cb_mult %d %d %d\n", g->uv_mult[0], g->uv_luma_mult[0], g->uv_offset[0]); printf("grain_cr_mult %d %d %d\n", g->uv_mult[1], g->uv_luma_mult[1], g->uv_offset[1]);
    ONE("grain_overlap", g->overlap_flag); ONE("grain_clip", g->clip_to_restricted_range);
}

int main(int argc, char **argv)
{
    void *l = dlopen(argv[1], RTLD_NOW);
    if (argc != 3 || !l) { fprintf(stderr, "%s\n", l ? "two arguments" : dlerror()); return 2; }
#define GET(name) __typeof__(name) *x_##name = (__typeof__(name) *)dlsym(l, #name)
    GET(dav1d_default_settings); GET(dav1d_open); GET(dav1d_data_create); GET(dav1d_send_data); GET(dav1d_get_picture); GET(dav1d_picture_unref); GET(dav1d_data_unref);
    Dav1dSettings s;
    x_dav1d_default_settings(&s);
    s.n_threads = 1; s.max_frame_delay = 1; s.output_invisible_frames = 1; s.all_layers = 1;
    s.logger.callback = NULL;
    Dav1dContext *c;
    if (x_dav1d_open(&c, &s)) return 3;
    FILE *f = fopen(argv[2], "rb");
    unsigned char n[4];
    for (int k = 0; fread(n, 1, 4, f) == 4; k++) {
        Dav1dData data = {0};
        size_t size = n[0] | n[1] << 8 | n[2] << 16 | (size_t)n[3] << 24;
        if (fread(x_dav1d_data_create(&data, size), 1, size, f) != size) return 4;
        do {
            int r = x_dav1d_send_data(c, &data);
            if (r < 0 && r != DAV1D_ERR(EAGAIN)) { printf("packet %d\nerror %d\n", k, r); x_dav1d_data_unref(&data); }
            Dav1dPicture p = {0};
            while (!x_dav1d_get_picture(c, &p)) { printf("packet %d\n", k); say(p.frame_hdr); x_dav1d_picture_unref(&p); memset(&p, 0, sizeof p); }
        } while (data.sz);
    }
    return 0;
}
