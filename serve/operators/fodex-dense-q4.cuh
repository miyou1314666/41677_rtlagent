template<int K, int N, int B, int U, bool FUSED>
__launch_bounds__(32, 1)
static __global__ void fodex_dense_q4(
        const block_q4_K * __restrict__ weights,
        const block_q4_K * __restrict__ gate,
        const block_q8_1 * __restrict__ activations,
        float * __restrict__ output) {
    const int lane = threadIdx.x;
    const int row = blockIdx.x;
    const block_q4_K * w = weights + row * (K / QK_K);
    const block_q4_K * g = gate ? gate + row * (K / QK_K) : nullptr;
    float values[B] = {};
    float gates[B] = {};
#pragma clang loop unroll_count(U)
    for (int k = lane / 16; k < K / QK_K; k += 2) {
#pragma unroll
        for (int col = 0; col < B; ++col) {
            const block_q8_1 * a = activations + col * (K / QK8_1) + k * (QK_K / QK8_1);
            values[col] += vec_dot_q4_K_q8_1(w, a, k, 2 * (lane % 16));
            if constexpr (FUSED) {
                gates[col] += vec_dot_q4_K_q8_1(g, a, k, 2 * (lane % 16));
            }
        }
    }
#pragma unroll
    for (int col = 0; col < B; ++col) {
        float value = warp_reduce_sum<32>(values[col]);
        if constexpr (FUSED) {
            const float gate_value = warp_reduce_sum<32>(gates[col]);
            value *= ggml_cuda_op_silu_single(gate_value);
        }
        if (lane == 0) {
            output[col * N + row] = value;
        }
    }
}

template<int K, int N, int B, int U>
static void fodex_dense_q4_launch(const void * weights, const void * gate, const void * activations,
                                  float * output, cudaStream_t stream) {
    const ggml_cuda_kernel_launch_params params(dim3(N), dim3(32), 0, stream);
    if (gate) {
        ggml_cuda_kernel_launch(fodex_dense_q4<K, N, B, U, true>, params,
            (const block_q4_K *) weights, (const block_q4_K *) gate, (const block_q8_1 *) activations, output);
    } else {
        ggml_cuda_kernel_launch(fodex_dense_q4<K, N, B, U, false>, params,
            (const block_q4_K *) weights, (const block_q4_K *) nullptr, (const block_q8_1 *) activations, output);
    }
}

template<int K, int N, int B>
static void fodex_dense_q4_unroll(int unroll, const void * weights, const void * gate,
                                 const void * activations, float * output, cudaStream_t stream) {
    if (unroll == 1) {
        fodex_dense_q4_launch<K, N, B, 1>(weights, gate, activations, output, stream);
    } else if (unroll == 2) {
        fodex_dense_q4_launch<K, N, B, 2>(weights, gate, activations, output, stream);
    } else {
        fodex_dense_q4_launch<K, N, B, 4>(weights, gate, activations, output, stream);
    }
}

template<int K, int N>
static void fodex_dense_q4_batch(int batch, int unroll, const void * weights, const void * gate,
                                const void * activations, float * output, cudaStream_t stream) {
    if (batch == 1) { fodex_dense_q4_unroll<K, N, 1>(unroll, weights, gate, activations, output, stream); }
    if (batch == 2) { fodex_dense_q4_unroll<K, N, 2>(unroll, weights, gate, activations, output, stream); }
    if (batch == 3) { fodex_dense_q4_unroll<K, N, 3>(unroll, weights, gate, activations, output, stream); }
    if (batch == 4) { fodex_dense_q4_unroll<K, N, 4>(unroll, weights, gate, activations, output, stream); }
}

static bool fodex_dense_q4_dispatch(const ggml_tensor * weights, const ggml_tensor * input,
                                    ggml_tensor * output, const ggml_cuda_mm_fusion_args_device & fusion,
                                    const void * activations, cudaStream_t stream) {
    static const int unroll = []() {
        const char * s = std::getenv("FODEX_DENSE_Q4_UNROLL");
        return s ? std::atoi(s) : 0;
    }();
    if (unroll != 1 && unroll != 2 && unroll != 4) { return false; }
    if (weights->type != GGML_TYPE_Q4_K || input->type != GGML_TYPE_F32 || output->type != GGML_TYPE_F32 ||
        input->ne[1] < 1 || input->ne[1] > 4 || weights->ne[2] != 1 || weights->ne[3] != 1 ||
        input->ne[2] != 1 || input->ne[3] != 1 || output->ne[2] != 1 || output->ne[3] != 1 ||
        !ggml_is_contiguous(weights) || !ggml_is_contiguous(input) || !ggml_is_contiguous(output) ||
        !GGML_CUDA_CC_IS_RDNA3_0(ggml_cuda_info().devices[ggml_cuda_get_device()].cc)) { return false; }
    if (fusion.x_bias || fusion.gate_bias || fusion.x_scale || fusion.gate_scale ||
        (fusion.gate && fusion.glu_op != GGML_GLU_OP_SWIGLU)) { return false; }
    const int k = weights->ne[0], n = weights->ne[1], b = input->ne[1];
    if (GGML_PAD(k, MATRIX_ROW_PADDING) != k) { return false; }
    const void * gate = fusion.gate;
    if (k == 5120 && n == 17408) { fodex_dense_q4_batch<5120,17408>(b,unroll,weights->data,gate,activations,(float *)output->data,stream); }
    else if (k == 17408 && n == 5120) { fodex_dense_q4_batch<17408,5120>(b,unroll,weights->data,gate,activations,(float *)output->data,stream); }
    else if (k == 5120 && n == 10240) { fodex_dense_q4_batch<5120,10240>(b,unroll,weights->data,gate,activations,(float *)output->data,stream); }
    else if (k == 5120 && n == 6144) { fodex_dense_q4_batch<5120,6144>(b,unroll,weights->data,gate,activations,(float *)output->data,stream); }
    else if (k == 5120 && n == 12288) { fodex_dense_q4_batch<5120,12288>(b,unroll,weights->data,gate,activations,(float *)output->data,stream); }
    else { return false; }
    return true;
}
