#include<bits/stdc++.h>
using namespace std;
int main(){
    int m,n,p,q,num=0,max=0,maxi=0,maxj=0;
    cin>>m>>n>>p>>q;
    int a[m+1][n+1];
    for(int i=0;i<m;i++){
        for(int j=0;j<n;j++){
            cin>>a[i][j];
        }
    }
    for(int i=0;i<m-p;i++){
        for(int j=0;j<n-q;j++){
            num=0;
            for(int x=i;x<i+p;x++){
                for(int y=j;y<j+q;y++){
                    num+=a[x][y];
                }
            }
            if(num>max){
                max=num;
                maxi=i+1;
                maxj=j+1;
            }
        }
    }
    cout<<max<<" "<<maxi<<" "<<maxj;
    return 0;
}
