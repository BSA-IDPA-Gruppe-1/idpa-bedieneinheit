/* Misst 2 s lang die Pulslängen an einem GPIO des Pi 5 (RP1, nur lesend über /dev/gpiomem0). */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <time.h>
#include <math.h>
static inline uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
int main(int argc,char**argv){
  if(argc<2){fprintf(stderr,"GPIO angeben\n");return 1;}
  int pin=atoi(argv[1]);
  int fd=open("/dev/gpiomem0",O_RDONLY|O_SYNC); if(fd<0){perror("gpiomem0");return 1;}
  volatile uint32_t*m=mmap(0,0x30000,PROT_READ,MAP_SHARED,fd,0); if(m==MAP_FAILED){perror("mmap");return 1;}
  volatile uint32_t*ein=m+(0x10000+0x08)/4; uint32_t maske=1u<<pin;
  uint64_t ende=ns()+2000000000ull, hoch=0; int alt=(*ein&maske)!=0, n=0;
  double s=0,s2=0,mn=1e9,mx=0; int ueber20=0;
  while(ns()<ende){int l=(*ein&maske)!=0; if(l!=alt){uint64_t t=ns(); if(l) hoch=t; else if(hoch){double w=(t-hoch)/1000.0; s+=w;s2+=w*w; if(w<mn)mn=w; if(w>mx)mx=w; n++;} alt=l;}}
  if(!n){printf("GPIO%-2d keine Pulse gefunden\n",pin);return 0;}
  double mit=s/n, sd=sqrt(s2/n-mit*mit);
  printf("GPIO%-2d %3d Pulse  Mittel %7.1f us  min %7.1f  max %7.1f  Streuung %5.1f us\n",pin,n,mit,mn,mx,sd);
  return 0;}
