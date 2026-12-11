#include<bits/stdc++.h>
using namespace std;
int main(){
    int n,m,p,q,sum=0,sumx=-1,sumi=0,sumj=0;
    cin>>n>>m>>p>>q;
    int a[101][101];
    for(int i=1;i<=n;i++){
        for(int j=1;j<=m;j++){
            cin>>a[i][j];
        }
    }
    for(int i=1;i<=n;i++){
        for(int j=1;j<=m;j++){
            for(int f=i;f<=p+i-1;f++){
                for(int g=j;g<=q+j-1;g++){
                    sum+=a[f][g];
                    if(sum>sumx){
                        sumx=sum;
                        sumi=f;
                        sumj=g;
                    }
                }
            }
        }
    }
    cout<<sumx<<" "<<sumi<<" "<<sumj;
    return 0;
}
