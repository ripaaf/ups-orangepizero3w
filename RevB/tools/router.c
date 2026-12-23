/* Negotiated-congestion (PathFinder) grid router for the Rev B board.
 *   router in.txt out.txt [max_iterations]
 * 0.1 mm grid, 3 routing layers: 0=F.Cu 1=In2.Cu 2=B.Cu (In1.Cu is a solid GND
 * plane: every GND pad is simply routed to the nearest legal via).
 * kinds: 0 = 0.15 mm track, 1 = 0.20 mm track, 2 = via (0.5/0.3 mm)
 *
 * input:  W H nnets
 *         N net kind isgnd
 *         P net layermask smd drill n x y ...     pad polygon (net -1 = no net)
 *         V net x y                               fixed via
 *         Z net layer n x y ...                   copper pour (priority zone)
 *         K net layer n x y ...                   neck reserved for that net
 * output: T net layer w x1 y1 x2 y2 | A net x y | F net (failed) | S x y (stitch)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#define G 0.1
#define CLR 0.160
#define EDGE 0.30
#define MAXN 200
static const double RK[3]={0.075,0.10,0.25};
#define DRILL_R 0.15
#define HOLE2HOLE 0.26
static double W,H; static int nx,ny,nc,nn;
static int kind_[MAXN],isg[MAXN];
#define ID(l,c) ((l)*nc+(c))
static int16_t *own[3];           /* -2 free, -1 blocked, n owner */
static uint8_t *occ[3];
static float *hist[2];            /* 0 tracks (3 layers) 1 vias (1 layer) */
static int16_t *pour;             /* owner of a pour on that layer or -1 */
typedef struct{int net,mask,smd;double drill;int n;double *p;double x0,y0,x1,y1;int comp;}Pad;
static Pad *pads;static int np;
typedef struct{int net;double x,y;int comp;}FV; static FV *fv;static int nfv;
typedef struct{int net,layer,n;double*p;int comp;}Pour; static Pour zs[100];static int nz; static Pour ks[100];static int nk;
static int inpoly(double*p,int n,double x,double y){int c=0;for(int i=0,j=n-1;i<n;j=i++){double xi=p[2*i],yi=p[2*i+1],xj=p[2*j],yj=p[2*j+1];if((yi>y)!=(yj>y)&&x<(xj-xi)*(y-yi)/(yj-yi)+xi)c=!c;}return c;}
static double dpoly(double*p,int n,double x,double y){if(inpoly(p,n,x,y))return 0;double b=1e9;for(int i=0,j=n-1;i<n;j=i++){double ax=p[2*j],ay=p[2*j+1],dx=p[2*i]-ax,dy=p[2*i+1]-ay,L=dx*dx+dy*dy,t=L>0?((x-ax)*dx+(y-ay)*dy)/L:0;if(t<0)t=0;if(t>1)t=1;double d=hypot(ax+t*dx-x,ay+t*dy-y);if(d<b)b=d;}return b;}
static void setown(int k,int id,int net){int16_t*o=&own[k][id];if(net<0)*o=-1;else if(*o==-2)*o=net;else if(*o!=net)*o=-1;}
#define CX(c) (((c)%nx)*G)
#define CY(c) (((c)/nx)*G)
static void statics(void){
  for(int k=0;k<3;k++)for(int i=0;i<3*nc;i++){int c=i%nc;double x=CX(c),y=CY(c),r=RK[k]+EDGE;
    int b=x<r||y<r||x>W-r||y>H-r; /* 1 mm corner radius */
    double cx=x<1?1:(x>W-1?W-1:x),cy=y<1?1:(y>H-1?H-1:y);if(cx!=x&&cy!=y&&hypot(x-cx,y-cy)>1-r)b=1;
    own[k][i]=b?-1:-2;}
  for(int i=0;i<np;i++){Pad*p=&pads[i];double m=0.95;int a0=(int)((p->x0-m)/G),a1=(int)((p->x1+m)/G)+1,b0=(int)((p->y0-m)/G),b1=(int)((p->y1+m)/G)+1;
    if(a0<0)a0=0;if(b0<0)b0=0;if(a1>=nx)a1=nx-1;if(b1>=ny)b1=ny-1;
    for(int b=b0;b<=b1;b++)for(int a=a0;a<=a1;a++){int c=b*nx+a;double d=dpoly(p->p,p->n,a*G,b*G);
      for(int l=0;l<3;l++)if(p->mask>>l&1){for(int k=0;k<2;k++)if(d<RK[k]+CLR+(p->net<0&&p->drill>0?0.1:0))setown(k,ID(l,c),p->net);}
      if(d<RK[2]+CLR+(p->net<0&&p->drill>0?0.1:0))for(int l=0;l<3;l++)setown(2,ID(l,c),p->net);
      if(p->smd&&d<RK[2]+0.02)for(int l=0;l<3;l++)setown(2,ID(l,c),-1);      /* no via in SMD pads */
      if(p->drill>0&&d<RK[2]+0.05)for(int l=0;l<3;l++)setown(2,ID(l,c),-1);
    }}
  for(int i=0;i<nfv;i++){FV*v=&fv[i];int A=(int)lround(v->x/G),B=(int)lround(v->y/G);
    for(int b=B-8;b<=B+8;b++)for(int a=A-8;a<=A+8;a++)if(a>=0&&b>=0&&a<nx&&b<ny){double d=hypot(a*G-v->x,b*G-v->y);int c=b*nx+a;
      for(int l=0;l<3;l++){for(int k=0;k<3;k++)if(d<RK[2]+RK[k]+CLR)setown(k,ID(l,c),v->net);if(d<2*DRILL_R+HOLE2HOLE)setown(2,ID(l,c),-1);}}}
  for(int i=0;i<nk;i++)for(int c=0;c<nc;c++){double d=dpoly(ks[i].p,ks[i].n,CX(c),CY(c));     /* reserved necks */
    for(int k=0;k<2;k++)if(d<RK[k]+CLR)setown(k,ID(ks[i].layer,c),ks[i].net);
    if(d<RK[2]+CLR)for(int l=0;l<3;l++)setown(2,ID(l,c),ks[i].net);}
  for(int i=0;i<3*nc;i++)pour[i]=-1;
  for(int z=0;z<nz;z++)for(int c=0;c<nc;c++)if(inpoly(zs[z].p,zs[z].n,CX(c),CY(c)))pour[ID(zs[z].layer,c)]=zs[z].net;
}
/* ---------------- per net results */
typedef struct{int *cells,n,cap;}Vec; static void push(Vec*v,int x){if(v->n==v->cap){v->cap=v->cap?2*v->cap:64;v->cells=realloc(v->cells,v->cap*sizeof(int));}v->cells[v->n++]=x;}
static Vec path[MAXN];            /* sequences of node ids separated by -1 */
static Vec vias[MAXN];            /* cells */
static Vec stk[3][MAXN];          /* stamped ids */
static int *mark[3],markid; static int failcnt[MAXN];
static void disc(int net,int l,int c,double r){int A=c%nx,B=c/nx;for(int k=0;k<3;k++){double R=r+CLR+RK[k];int m=(int)(R/G)+1;
  for(int b=B-m;b<=B+m;b++)for(int a=A-m;a<=A+m;a++)if(a>=0&&b>=0&&a<nx&&b<ny&&hypot(a-A,b-B)*G<R-1e-9){int id=ID(l,b*nx+a);if(mark[k][id]!=markid){mark[k][id]=markid;occ[k][id]++;push(&stk[k][net],id);}}}}
static void ripup(int n){for(int k=0;k<3;k++){for(int i=0;i<stk[k][n].n;i++)occ[k][stk[k][n].cells[i]]--;stk[k][n].n=0;}path[n].n=0;vias[n].n=0;}
static void stampnet(int n){markid++;for(int i=0;i<path[n].n;i++)if(path[n].cells[i]>=0){int id=path[n].cells[i];disc(n,id/nc,id%nc,RK[kind_[n]]);}for(int i=0;i<vias[n].n;i++)for(int l=0;l<3;l++)disc(n,l,vias[n].cells[i],RK[2]);}
/* ---------------- heap */
typedef struct{float d;int id;}HN; static HN*hp;static int hn,hcap;
static void hpush(float d,int id){if(hn+1>=hcap){hcap=hcap?hcap*2:1<<16;hp=realloc(hp,hcap*sizeof(HN));}int i=++hn;while(i>1&&hp[i/2].d>d){hp[i]=hp[i/2];i/=2;}hp[i].d=d;hp[i].id=id;}
static HN hpop(void){HN r=hp[1],x=hp[hn--];int i=1;while(2*i<=hn){int j=2*i;if(j<hn&&hp[j+1].d<hp[j].d)j++;if(hp[j].d>=x.d)break;hp[i]=hp[j];i=j;}hp[i]=x;return r;}
static float *dist;static int *from;static int *comp;static int *vis;static int visid;
static double pres,hinc=0.6;static int hard;
static int parent[4000];static int fnd(int x){while(parent[x]!=x)x=parent[x]=parent[parent[x]];return x;}
static int ok_static(int k,int id,int n){int o=own[k][id];return o==-2||o==n;}
static int viaok(int c,int n){for(int l=0;l<3;l++)if(!ok_static(2,ID(l,c),n))return 0;
  for(int i=0;i<vias[n].n;i++){int d=vias[n].cells[i];if(d!=c&&hypot(d%nx-c%nx,d/nx-c/nx)*G<2*DRILL_R+HOLE2HOLE)return 0;}return 1;}
static int isvia(int c,int n){for(int i=0;i<vias[n].n;i++)if(vias[n].cells[i]==c)return 1;return 0;}
static double occcost(int k,int id){int o=occ[k][id];return o?(hard?1e6:pres*o):0;}
static int route(int n){
  ripup(n);int K=kind_[n],ncomp=0,fails=0;
  for(int i=0;i<3*nc;i++)comp[i]=-1;
  static int plist[4000];int pn=0;
  /* components: pours first */
  for(int z=0;z<nz;z++)if(zs[z].net==n){zs[z].comp=ncomp;parent[ncomp]=ncomp;ncomp++;}
  for(int c=0;c<nc;c++)for(int l=0;l<3;l++)if(pour[ID(l,c)]==n&&ok_static(K,ID(l,c),n)){for(int z=0;z<nz;z++)if(zs[z].net==n&&zs[z].layer==l&&inpoly(zs[z].p,zs[z].n,CX(c),CY(c))){if(comp[ID(l,c)]<0)comp[ID(l,c)]=zs[z].comp;else{int a=fnd(comp[ID(l,c)]),b=fnd(zs[z].comp);if(a!=b)parent[a]=b;}}}
  for(int i=0;i<nfv;i++)if(fv[i].net==n){int me=ncomp++;parent[me]=me;fv[i].comp=me;int c=(int)lround(fv[i].y/G)*nx+(int)lround(fv[i].x/G);
    for(int l=0;l<3;l++){int id=ID(l,c);if(comp[id]>=0)parent[fnd(me)]=fnd(comp[id]);else comp[id]=me;}}
  for(int i=0;i<np;i++)if(pads[i].net==n){Pad*p=&pads[i];int me=ncomp++;parent[me]=me;p->comp=me;plist[pn++]=i;
    int a0=(int)floor(p->x0/G),a1=(int)ceil(p->x1/G),b0=(int)floor(p->y0/G),b1=(int)ceil(p->y1/G),cnt=0;
    for(int l=0;l<3;l++)if(p->mask>>l&1)for(int b=b0;b<=b1;b++)for(int a=a0;a<=a1;a++){if(a<0||b<0||a>=nx||b>=ny)continue;int c=b*nx+a,id=ID(l,c);if(!inpoly(p->p,p->n,a*G,b*G)||!ok_static(K,id,n))continue;cnt++;
      if(comp[id]>=0){int x=fnd(comp[id]),y=fnd(me);if(x!=y)parent[x]=y;}comp[id]=me;}
    if(!cnt){fprintf(stderr,"pad of net %d at %.2f,%.2f has no grid access\n",n,p->x0,p->y0);}
  }
  int plane=-1; if(isg[n]){plane=ncomp;parent[ncomp]=ncomp;ncomp++;
    for(int i=0;i<pn;i++)if(pads[plist[i]].drill>0)parent[fnd(pads[plist[i]].comp)]=fnd(plane);
    for(int i=0;i<nfv;i++)if(fv[i].net==n)parent[fnd(fv[i].comp)]=fnd(plane);}
  /* grow: take a component, search to any other */
  for(;;){
    int src=-1,others=0;
    for(int i=0;i<pn;i++){int r=fnd(pads[plist[i]].comp);if(pads[plist[i]].smd==9)continue;if(plane>=0&&r==fnd(plane))continue;if(src<0)src=r;else if(r!=src)others=1;}
    if(src<0)break;
    if(plane<0&&!others){int need=0;for(int z=0;z<nz;z++)if(zs[z].net==n&&fnd(zs[z].comp)!=src)need=1;if(!need)break;}
    visid++;hn=0;int goal=-1,gvia=0;
    for(int i=0;i<3*nc;i++)if(comp[i]>=0&&fnd(comp[i])==src){dist[i]=0;from[i]=-1;vis[i]=visid;hpush(0,i);}
    while(hn){HN h=hpop();int id=h.id;if(h.d>dist[id]+1e-6)continue;int l=id/nc,c=id%nc;
      if(id>=3*nc){goal=id;break;}
      if(comp[id]>=0&&fnd(comp[id])!=src){goal=id;break;}
      int a=c%nx,b=c/nx;
      for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++)if(dx||dy){int A=a+dx,B=b+dy;if(A<0||B<0||A>=nx||B>=ny)continue;int t=ID(l,B*nx+A);if(!ok_static(K,t,n))continue;
        double st=(dx&&dy)?1.4142:1;double m=1+hist[0][t]+occcost(K,t);int po=pour[t];if(po>=0&&po!=n)m+=isg[n]?3:(l==1?5:45);if(po==n)m*=0.5;
        float nd=h.d+st*m;if(vis[t]!=visid||nd<dist[t]-1e-6){vis[t]=visid;dist[t]=nd;from[t]=id;hpush(nd,t);}}
      int iv=isvia(c,n);
      if(iv||viaok(c,n)){double o=0;if(!iv)for(int q=0;q<3;q++)o+=occcost(2,ID(q,c));double vc=iv?0:14+hist[1][c]*10+o*10;
        if(!iv)for(int q=0;q<3;q++){int po=pour[ID(q,c)];if(po>=0&&po!=n)vc+=q==1?8:25;}
        if(plane>=0){float nd=h.d+vc*0.5f;int t=3*nc; if(vis[t]!=visid||nd<dist[t]){vis[t]=visid;dist[t]=nd;from[t]=id;hpush(nd,t);}}
        for(int q=0;q<3;q++)if(q!=l){int t=ID(q,c);if(!ok_static(K,t,n))continue;float nd=h.d+vc;if(vis[t]!=visid||nd<dist[t]-1e-6){vis[t]=visid;dist[t]=nd;from[t]=id;hpush(nd,t);}}}
    }
    if(goal<0){fails++;/* mark pad as given up */for(int i=0;i<pn;i++)if(fnd(pads[plist[i]].comp)==src)pads[plist[i]].smd|=0x100;
      /* merge into nothing: drop component */ int other=-1;for(int i=0;i<ncomp;i++)if(fnd(i)!=src){other=fnd(i);break;} if(other<0)break;parent[src]=other;continue;}
    int me=src,id=goal; if(goal>=3*nc){id=from[goal];int c=id%nc;if(!isvia(c,n))push(&vias[n],c);parent[fnd(me)]=fnd(plane);me=fnd(plane);for(int l=0;l<3;l++)if(comp[ID(l,c)]<0)comp[ID(l,c)]=me;}
    else{parent[src]=fnd(comp[goal]);me=fnd(src);}
    push(&path[n],-1);
    while(id>=0){push(&path[n],id);comp[id]=comp[id]<0?me:comp[id];int f=from[id];if(f>=0&&f/nc!=id/nc){int c=id%nc;if(!isvia(c,n))push(&vias[n],c);for(int l=0;l<3;l++)if(comp[ID(l,c)]<0)comp[ID(l,c)]=me;push(&path[n],-1);}id=f;}
  }
  stampnet(n);failcnt[n]=fails;return fails;
}
static int conflicts(int n,int upd){int K=kind_[n],x=0;for(int i=0;i<path[n].n;i++){int id=path[n].cells[i];if(id>=0&&occ[K][id]>1){x++;if(upd)hist[0][id]+=hinc;}}
  for(int i=0;i<vias[n].n;i++){int c=vias[n].cells[i],h=0;for(int l=0;l<3;l++)if(occ[2][ID(l,c)]>1)h=1;if(h){x++;if(upd)hist[1][c]+=hinc;}}return x;}
int main(int ac,char**av){
  FILE*f=fopen(av[1],"r");int maxit=ac>3?atoi(av[3]):120;if(fscanf(f,"%lf %lf %d",&W,&H,&nn)!=3)return 1;
  nx=(int)lround(W/G)+1;ny=(int)lround(H/G)+1;nc=nx*ny;pads=calloc(3000,sizeof(Pad));fv=calloc(3000,sizeof(FV));char t[8];
  while(fscanf(f,"%7s",t)==1){
    if(*t=='N'){int a,b,c;fscanf(f,"%d %d %d",&a,&b,&c);kind_[a]=b;isg[a]=c;}
    else if(*t=='P'){Pad*p=&pads[np++];fscanf(f,"%d %d %d %lf %d",&p->net,&p->mask,&p->smd,&p->drill,&p->n);p->p=malloc(16*p->n);p->x0=p->y0=1e9;p->x1=p->y1=-1e9;for(int i=0;i<p->n;i++){double x,y;fscanf(f,"%lf %lf",&x,&y);p->p[2*i]=x;p->p[2*i+1]=y;if(x<p->x0)p->x0=x;if(x>p->x1)p->x1=x;if(y<p->y0)p->y0=y;if(y>p->y1)p->y1=y;}}
    else if(*t=='V'){fscanf(f,"%d %lf %lf",&fv[nfv].net,&fv[nfv].x,&fv[nfv].y);nfv++;}
    else if(*t=='Z'||*t=='K'){Pour*z=*t=='Z'?&zs[nz++]:&ks[nk++];fscanf(f,"%d %d %d",&z->net,&z->layer,&z->n);z->p=malloc(16*z->n);for(int i=0;i<2*z->n;i++)fscanf(f,"%lf",&z->p[i]);}}
  fclose(f);
  for(int k=0;k<3;k++){own[k]=malloc(3*nc*2);occ[k]=calloc(3*nc,1);mark[k]=calloc(3*nc,4);}hist[0]=calloc(3*nc,4);hist[1]=calloc(nc,4);pour=malloc(3*nc*2);
  dist=malloc((3*nc+1)*4);from=malloc((3*nc+1)*4);comp=malloc((3*nc+1)*4);vis=calloc(3*nc+1,4);
  statics();
  int ord[MAXN];double key[MAXN];for(int n=0;n<nn;n++){double x0=1e9,x1=-1e9,y0=1e9,y1=-1e9;for(int i=0;i<np;i++)if(pads[i].net==n){if(pads[i].x0<x0)x0=pads[i].x0;if(pads[i].x1>x1)x1=pads[i].x1;if(pads[i].y0<y0)y0=pads[i].y0;if(pads[i].y1>y1)y1=pads[i].y1;}key[n]=isg[n]?-1:(x1-x0)+(y1-y0);ord[n]=n;}
  for(int i=0;i<nn;i++)for(int j=i+1;j<nn;j++)if(key[ord[j]]<key[ord[i]]){int q=ord[i];ord[i]=ord[j];ord[j]=q;}
  pres=0.6;int best=1<<30;
  for(int it=0;it<maxit;it++){int nr=0;
    for(int i=0;i<nn;i++){int n=ord[i];if(it==0||conflicts(n,0)||(it%10==0&&failcnt[n])){route(n);nr++;}}
    int tot=0,bad=0,fl=0;for(int n=0;n<nn;n++){int c=conflicts(n,1);tot+=c;bad+=c>0;fl+=failcnt[n];}
    if(it<3||it%5==0||!tot)fprintf(stderr,"it %d rerouted %d conflict cells %d nets %d failed %d\n",it,nr,tot,bad,fl);
    if(tot<best)best=tot;if(!tot)break;pres*=1.25;if(pres>30)pres=30;if(it>20)hinc=1.5;}
  FILE*o=fopen(av[2],"w");int left=0;
  for(int n=0;n<nn;n++){int c=conflicts(n,0);if(c||failcnt[n]){fprintf(o,"F %d %d %d\n",n,c,failcnt[n]);left++;}
    int K=kind_[n];int i=0;while(i<path[n].n){if(path[n].cells[i]<0){i++;continue;}int s=path[n].cells[i],j=i+1;
        if(j>=path[n].n||path[n].cells[j]<0){i=j;continue;}
        int l=s/nc,d=path[n].cells[j]-s;while(j+1<path[n].n&&path[n].cells[j+1]>=0&&path[n].cells[j+1]-path[n].cells[j]==d)j++;
        int a=s%nc,b=path[n].cells[j]%nc;fprintf(o,"T %d %d %.3f %.2f %.2f %.2f %.2f\n",n,l,2*RK[K],CX(a),CY(a),CX(b),CY(b));i=j;if(j+1>=path[n].n||path[n].cells[j+1]<0)i=j+1;}
    for(int q=0;q<vias[n].n;q++)fprintf(o,"A %d %.2f %.2f\n",n,CX(vias[n].cells[q]),CY(vias[n].cells[q]));}
  /* GND stitching: free via sites, 2 mm apart, outside foreign pours */
  int g=-1;for(int n=0;n<nn;n++)if(isg[n])g=n;
  if(g>=0){static double sx[5000],sy[5000];int ns=0;for(int i=0;i<np;i++)if(pads[i].net==g&&pads[i].drill>0&&ns<5000){sx[ns]=(pads[i].x0+pads[i].x1)/2;sy[ns++]=(pads[i].y0+pads[i].y1)/2;}
    for(int i=0;i<nfv;i++)if(fv[i].net==g){sx[ns]=fv[i].x;sy[ns++]=fv[i].y;}for(int i=0;i<vias[g].n;i++){sx[ns]=CX(vias[g].cells[i]);sy[ns++]=CY(vias[g].cells[i]);}
    for(int c=0;c<nc;c++){int okv=1;for(int l=0;l<3&&okv;l++){int id=ID(l,c);if(!ok_static(2,id,g)||(pour[id]>=0&&pour[id]!=g))okv=0;if(occ[2][id]){int s=0;for(int q=0;q<stk[2][g].n&&!s;q++)if(stk[2][g].cells[q]==id)s=1;if(occ[2][id]-s>0)okv=0;}}
      if(!okv)continue;double x=CX(c),y=CY(c);for(int i=0;i<ns;i++)if(hypot(sx[i]-x,sy[i]-y)<2.0){okv=0;break;}if(okv&&ns<5000){sx[ns]=x;sy[ns++]=y;fprintf(o,"S %.2f %.2f\n",x,y);}}}
  fclose(o);fprintf(stderr,"done: %d nets with problems\n",left);return left?2:0;}
