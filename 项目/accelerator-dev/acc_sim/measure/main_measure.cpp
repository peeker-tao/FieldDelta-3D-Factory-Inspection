// 演示用测速驱动：跑一次加速器仿真，输出周期数 / 墙钟耗时 / BFS 层次
#include "Accelerator.h"
#include <chrono>

extern int clk;
extern int VTX_NUM;
extern int VERTEX_BRAM[CORE_NUM][MAX_VERTEX_NUM / CORE_NUM + 1];

int main(int argc, char **argv) {
    if (argc < 5) {
        printf("usage: measure <off> <edge> <root> <max_clk>\n");
        return 1;
    }
    int root = atoi(argv[3]);
    int max_clk = atoi(argv[4]);

    auto t0 = std::chrono::steady_clock::now();
    _main(argv[1], argv[2], root, max_clk);
    auto t1 = std::chrono::steady_clock::now();

    double wall = std::chrono::duration<double>(t1 - t0).count();

    // 统计 BFS 层次分布
    int max_level = 0, reach = 0;
    for (int i = 0; i < VTX_NUM; i++) {
        int v = VERTEX_BRAM[i % CORE_NUM][i / CORE_NUM];
        if (v >= 0) { reach++; if (v > max_level) max_level = v; }
    }
    printf("\n==== RESULT ====\n");
    printf("VERTEX_NUM=%d\n", VTX_NUM);
    printf("REACHED=%d\n", reach);
    printf("MAX_LEVEL=%d\n", max_level);
    printf("SIM_CYCLES=%d\n", clk);
    printf("WALL_SECONDS=%.3f\n", wall);
    printf("CYCLES_PER_SECOND=%.0f\n", wall > 0 ? clk / wall : 0);
    return 0;
}
