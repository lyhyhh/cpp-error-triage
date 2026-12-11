#include<bits/stdc++.h>
using namespace std;
int main(){
    char a[55][55];
    int n,m,s;
    cin>>n>>m;
    for(int i=1;i<=n;i++){
        for(int j=1;j<=m;j++){
            cin>>a[i][j];
        }
    }
    for(int i=1;i<=n;i++){
        for(int j=1;j<=m;j++){
            if(a[i][j]=='.') a[i][j]=0;
            if(a[i][j]=='#') a[i][j]=1;
        }
    }
    
    return 0;
}
