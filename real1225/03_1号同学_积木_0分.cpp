#include<bits/stdc++.h>
using namespace std;
int main(){
    int m=0,n,a[10001];
    cin>>n;
    for(int i=1;i<=n;i++){
        cin>>a[i];
    }
    if(n%2==0){
        cout<<n/2;
    }else{
        cout<<(n-1)/2;
    }
    return 0;
}
