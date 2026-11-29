#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>

static pthread_barrier_t phase;
static int *(*address)(void);
static int *observed[2];
static int values[2];

static void *worker(void *arg) {
    int i = *(int*)arg;
    pthread_barrier_wait(&phase); /* both workers exist before loading the DSO */
    pthread_barrier_wait(&phase);
    observed[i] = address();
    values[i] = *observed[i];
    pthread_barrier_wait(&phase);
    /* Serialize writes even if the replacement provides shared storage. */
    if (i == 0) *observed[i] = 31;
    pthread_barrier_wait(&phase);
    if (i == 1) *observed[i] = 47;
    pthread_barrier_wait(&phase);
    values[i] = 100 * values[i] + *observed[i];
    pthread_barrier_wait(&phase);
    pthread_barrier_wait(&phase);
    return NULL;
}
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    pthread_barrier_init(&phase, NULL, 3);
    pthread_t threads[2];
    int ids[] = {0,1};
    for (int i=0; i<2; ++i) if (pthread_create(&threads[i], NULL, worker, &ids[i])) return 3;
    pthread_barrier_wait(&phase);
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib || !(address = (int *(*)(void))dlsym(lib, "address"))) return 4;
    for (int i=0; i<5; ++i) pthread_barrier_wait(&phase);
    printf("%d %d %d", observed[0] != observed[1], values[0], values[1]);
    pthread_barrier_wait(&phase);
    for (int i=0; i<2; ++i) pthread_join(threads[i], NULL);
    dlclose(lib);
    pthread_barrier_destroy(&phase);
}
