#include "ggml.h"
#include "ggml-backend.h"
#include <dlfcn.h>
#include <cstdio>
#include <vector>
#include <random>
#include <fstream>
#include <array>
int main(int argc,char**argv) {
    if (argc != 3) { return 2; }
    void * lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) { fprintf(stderr,"%s\n",dlerror()); return 3; }
    auto init = (ggml_backend_t(*)(int)) dlsym(lib,"ggml_backend_cuda_init");
    if (!init) { return 4; }
    ggml_backend_t gpu = init(0);
    if (!gpu) { return 5; }
    std::mt19937 rng(20261028);
    std::uniform_real_distribution<float> rand(-1,1);
    std::ofstream out(argv[2],std::ios::binary);
    for (auto shape : std::vector<std::array<int,2>>{{5120,17408},{17408,5120},{5120,10240},{5120,6144},{5120,12288}}) {
        int K=shape[0],N=shape[1];
        ggml_init_params params{64*1024*1024,nullptr,true};
        auto * ctx=ggml_init(params);
        auto * up=ggml_new_tensor_2d(ctx,GGML_TYPE_Q4_K,K,N);
        auto * gate=ggml_new_tensor_2d(ctx,GGML_TYPE_Q4_K,K,N);
        std::vector<ggml_tensor*> inputs,outputs;
        std::vector<ggml_cgraph*> graphs;
        for (int b=1;b<=4;b++) {
            auto * x=ggml_new_tensor_2d(ctx,GGML_TYPE_F32,K,b);inputs.push_back(x);
            auto * plain=ggml_mul_mat(ctx,up,x);
            auto * a=ggml_mul_mat(ctx,gate,x);
            auto * c=ggml_mul_mat(ctx,up,x);
            auto * fused=ggml_swiglu_split(ctx,a,c);
            for (auto * v : {plain,fused}) {
                auto * graph=ggml_new_graph_custom(ctx,128,false);
                ggml_build_forward_expand(graph,v);graphs.push_back(graph);outputs.push_back(v);
            }
        }
        auto * buffer=ggml_backend_alloc_ctx_tensors(ctx,gpu);
        if (!buffer) { return 6; }
        std::vector<float> raw((size_t)K*N);
        std::vector<char> quant(ggml_nbytes(up));
        for (auto * weight : {up,gate}) {
            for (auto & v : raw) { v=rand(rng); }
            if (ggml_quantize_chunk(GGML_TYPE_Q4_K,raw.data(),quant.data(),0,N,K,nullptr)!=quant.size()) { return 7; }
            ggml_backend_tensor_set(weight,quant.data(),0,quant.size());
        }
        for (int b=1;b<=4;b++) {
            std::vector<float> input(K*b);for (auto &v:input) { v=rand(rng); }
            ggml_backend_tensor_set(inputs[b-1],input.data(),0,input.size()*sizeof(float));
        }
        for (size_t i=0;i<graphs.size();i++) {
            if (ggml_backend_graph_compute(gpu,graphs[i])!=GGML_STATUS_SUCCESS) { return 8; }
            std::vector<float> v(ggml_nelements(outputs[i]));
            ggml_backend_tensor_get(outputs[i],v.data(),0,v.size()*sizeof(float));
            out.write((char*)v.data(),v.size()*sizeof(float));
            printf("{\"K\":%d,\"N\":%d,\"batch\":%zu,\"fusion_graph\":%s,\"elements\":%zu}\n",K,N,i/2+1,i%2?"true":"false",v.size());
            fflush(stdout);
        }
        ggml_backend_buffer_free(buffer);ggml_free(ctx);
    }
    ggml_backend_free(gpu);return 0;
}
